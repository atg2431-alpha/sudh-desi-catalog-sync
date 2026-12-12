"""Unit and integration tests for Sudh Desi catalog synchronization."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest

from main import run_sync
from src.loader import load_catalog, load_farmer_extract, load_openpyxl_workbook
from src.matcher import HybridCatalogMatcher
from src.models import DataIssue, load_config
from src.normalizer import (
    canonicalize_unit_value,
    extract_size_from_text,
    normalize_name_variants,
)
from src.updater import apply_manual_overrides, write_updated_product_excel


ROOT = Path(__file__).resolve().parent.parent
REAL_PRODUCT = ROOT / "assignment_data" / "Product Details XL.xls"
REAL_FARMER = ROOT / "assignment_data" / "Farmer Extract XL.xls"


def _make_workbook_file(path: Path, sheet_name: str, rows: list[list[object]]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    path.write_bytes(buf.getvalue())
    return path


def test_unit_canonicalization_and_hindi_sizes():
    assert canonicalize_unit_value(0.25, "kg") == (250.0, "g")
    assert canonicalize_unit_value(1.5, "ltr") == (1500.0, "ml")
    assert canonicalize_unit_value(1, "250gm") == (250.0, "g")

    assert extract_size_from_text("950 - 1050 gm") == (1000.0, "g")
    assert extract_size_from_text("ढाई सौ ग्राम ") == (250.0, "g")
    assert extract_size_from_text("आधा किलो") == (500.0, "g")
    assert extract_size_from_text("एक") == (1.0, "piece")


def test_name_normalization_splits_aliases_and_strips_noise():
    cfg = load_config()
    noise = cfg["guardrails"]["noise_tokens"]
    syn = cfg["synonyms"]

    clean, aliases, _ = normalize_name_variants("Palak / Spinach - Natural", noise, syn)
    assert "spinach" in aliases
    assert clean == "spinach"

    clean_rb, aliases_rb, _ = normalize_name_variants(
        "Raw Banana (For Curry) - Natural", noise, syn
    )
    assert clean_rb == "raw banana"
    assert aliases_rb == ("raw banana",)

    clean_caul, _, _ = normalize_name_variants("Cauliflower, 1 pc", noise, syn)
    assert clean_caul == "cauliflower"


def test_disguised_xls_loader_duplicates_missing_values_and_formula_fallback(tmp_path: Path):
    cfg = load_config()
    product_path = _make_workbook_file(
        tmp_path / "catalog.xls",
        "Products",
        [
            [
                "product_id",
                "parent_product_name",
                "child_product_name",
                "item_code",
                "price",
                "mrp_price",
                "stock",
                "quantity",
                "unit",
                "type",
                "Category",
                "Sub-category",
                "Brand",
                "Status",
            ],
            [
                "10",
                "Yellow Capsicum - Natural",
                "ढाई सौ ग्राम",
                "CODE10",
                69,
                70,
                2,
                250,
                "gm",
                "child_product",
                "Veggies & Fruits",
                "Salads",
                "Sudh Desi",
                "Enabled",
            ],
            [
                "11",
                "Yellow Capsicum - Natural",
                "500 gm",
                "CODE11",
                125,
                130,
                5,
                500,
                "gm",
                "child_product",
                "Veggies & Fruits",
                "Salads",
                "Sudh Desi",
                "Enabled",
            ],
            [" "] + [None] * 13,  # blank row between records should be skipped cleanly
            [
                "12",
                "Kanji Traditional Drink (Beetroot)",
                "250 ml",
                "CODE12",
                99,
                130,
                5,
                250,
                "ml",
                "child_product",
                "Ready to Eat",
                "Drinks",
                "Sudh Desi",
                "Enabled",
            ],
        ],
    )

    farmer_path = _make_workbook_file(
        tmp_path / "farmer.xls",
        "Product Orders",
        [
            [
                "Product name",
                "Product Category",
                "Ordered Quantity",
                "Delivered Qnty",
                "Unit",
                "Cost Price",
                "Pack Size",
                "Count of Pack",
                "Sale Price",
                "MRP",
            ],
            # Uncached formula + currency symbol + duplicate delivery batch
            ["Capsicum Yellow", "Vegetables", 1, 1, "kg", 150, 0.25, "=D2/G2", "₹55", 60],
            ["Yellow Capsicum", "Vegetables", 1, 1, "kg", 150, 0.25, None, None, None],
            # Should NOT cross-match into Ready-to-Eat Beetroot Kanji
            ["Beetroot Ooty", "Vegetables", 1.5, 1.5, "kg", 90, 0.5, 3, 59, 60],
        ],
    )

    issues: list[DataIssue] = []
    cat, fmt_c = load_catalog(product_path, cfg, issues)
    frm, fmt_f = load_farmer_extract(farmer_path, cfg, issues)

    assert fmt_c == "ooxml_xlsx"
    assert fmt_f == "ooxml_xlsx"
    assert len(cat) == 3
    assert any(i.issue_type == "empty_row_skipped" for i in issues)

    # Duplicate Yellow Capsicum batches should aggregate: 4 + 4 = 8 packs
    assert len(frm) == 2
    capsicum = next(i for i in frm if "capsicum" in i.clean_name)
    assert capsicum.count_of_pack == pytest.approx(8.0)
    assert capsicum.sale_price == 55.0

    # Fast mode without dense embeddings should still disambiguate 250gm & reject Beetroot Kanji
    cfg["matching"]["use_embeddings"] = False
    matcher = HybridCatalogMatcher(cat, cfg)
    res_map = {r.farmer_item.product_name: r for r in matcher.match_all(frm)}

    cap_res = res_map["Capsicum Yellow"]
    assert cap_res.decision == "AUTO_MATCHED"
    assert cap_res.matched_item is not None
    assert cap_res.matched_item.product_id == "10"
    assert cap_res.new_stock == 10.0  # 2 existing + 8 packs

    beet_res = res_map["Beetroot Ooty"]
    assert beet_res.decision == "UNMATCHED"


def test_missing_price_preservation_conflict_flag_and_manual_override(tmp_path: Path):
    cfg = load_config()
    product_path = _make_workbook_file(
        tmp_path / "catalog.xlsx",
        "Products",
        [
            [
                "product_id",
                "parent_product_name",
                "child_product_name",
                "item_code",
                "price",
                "mrp_price",
                "stock",
                "quantity",
                "unit",
                "type",
                "Category",
                "Sub-category",
                "Brand",
                "Status",
            ],
            [
                "1",
                "Rose Apple/Panneer - Natural",
                "आधा किलो",
                "C1",
                145,
                150,
                0,
                500,
                "gm",
                "child_product",
                "Veggies & Fruits",
                "Fruits",
                "Sudh Desi",
                "Enabled",
            ],
            [
                "2",
                "Rose Apple/Panneer - Natural",
                "एक किलो",
                "C2",
                279,
                300,
                10,
                1,
                "kg",
                "child_product",
                "Veggies & Fruits",
                "Fruits",
                "Sudh Desi",
                "Enabled",
            ],
            [
                "3",
                "Palak / Spinach - Natural",
                "-",
                "C3",
                29,
                30,
                100,
                1,
                "Bundle",
                "simple_product",
                "Veggies & Fruits",
                "Leafy Vegetables",
                "Sudh Desi",
                "Enabled",
            ],
        ],
    )
    farmer_path = _make_workbook_file(
        tmp_path / "farmer.xlsx",
        "Product Orders",
        [
            [
                "Product name",
                "Product Category",
                "Ordered Quantity",
                "Delivered Qnty",
                "Unit",
                "Cost Price",
                "Pack Size",
                "Count of Pack",
                "Sale Price",
                "MRP",
            ],
            # Missing Sale Price & MRP should preserve existing catalog prices
            ["Palak", "Leafy Vegetables", 5, 5, "Bundle", 20, 1, 5, None, None],
            # Conflicting prices across duplicate batches + pack-size mismatch vs catalog
            ["Rose Apple", "Fruits", 1, 1, "kg", 150, 0.25, 4, 45, 50],
            ["Rose Apple", "Fruits", 1, 1, "kg", 150, 0.25, 4, 48, 55],
        ],
    )

    summary, matcher = run_sync(
        product_path=product_path,
        farmer_path=farmer_path,
        output_dir=tmp_path / "out",
        use_embeddings=False,
        dry_run=True,
    )
    res_map = {r.farmer_item.product_name: r for r in summary.results}

    palak = res_map["Palak"]
    assert palak.decision == "AUTO_MATCHED"
    assert palak.new_price == 29.0
    assert palak.new_mrp == 30.0
    assert palak.new_stock == 105.0
    assert any("Missing Sale Price" in w for w in palak.warnings)

    rose = res_map["Rose Apple"]
    assert rose.decision == "AMBIGUOUS_REVIEW"
    assert rose.farmer_item.price_conflict is True
    assert any(i.issue_type == "duplicate_price_conflict" for i in summary.issues)

    # Human reviewer approves Candidate #1 (Row 2, 500 gm)
    apply_manual_overrides(summary, {"Rose Apple": rose.candidates[0].catalog_item}, matcher)
    out_xlsx = write_updated_product_excel(
        product_path, tmp_path / "out" / "manual_updated.xlsx", summary.results, cfg
    )
    wb = openpyxl.load_workbook(out_xlsx)
    ws = wb["Products"]
    assert ws.cell(2, 7).value == 8  # 0 + (4 + 4 packs)
    assert ws.cell(4, 5).value == 29  # Palak preserved price
    assert ws.cell(4, 7).value == 105


def test_end_to_end_real_assignment_files_and_cell_preservation(tmp_path: Path):
    if not REAL_PRODUCT.exists() or not REAL_FARMER.exists():
        pytest.skip("Real assignment Excel files not present")

    summary, _ = run_sync(
        product_path=REAL_PRODUCT,
        farmer_path=REAL_FARMER,
        output_dir=tmp_path,
        use_embeddings=True,
        use_llm=False,
        dry_run=False,
    )

    res_by_name = {r.farmer_item.product_name: r for r in summary.results}
    assert len(res_by_name) == 9

    # 1. Expected 4 accurate auto-matches
    palak = res_by_name["Palak"]
    assert palak.decision == "AUTO_MATCHED"
    assert palak.matched_item is not None and palak.matched_item.row_idx == 89
    assert (palak.new_price, palak.new_mrp, palak.new_stock) == (29.0, 30.0, 1035.0)

    ycap = res_by_name["Yellow Capsicum"]
    assert ycap.decision == "AUTO_MATCHED"
    assert ycap.matched_item is not None and ycap.matched_item.row_idx == 517
    assert (ycap.new_price, ycap.new_mrp, ycap.new_stock) == (55.0, 55.0, 8.0)

    rban = res_by_name["Raw Banana"]
    assert rban.decision == "AUTO_MATCHED"
    assert rban.matched_item is not None and rban.matched_item.row_idx == 527
    assert (rban.new_price, rban.new_mrp, rban.new_stock) == (21.0, 25.0, 5.0)

    papaya = res_by_name["Papaya"]
    assert papaya.decision == "AUTO_MATCHED"
    assert papaya.matched_item is not None and papaya.matched_item.row_idx == 522
    assert (papaya.new_price, papaya.new_mrp, papaya.new_stock) == (55.0, 55.0, 8.0)

    # 2. Expected 1 ambiguous manual review
    assert res_by_name["Rose Apple"].decision == "AMBIGUOUS_REVIEW"

    # 3. Expected 4 clean unmatched items
    for unmatched_name in ("Cauliflower, 1 pc", "Lettuce Green", "Mint Leaves", "Beetroot Ooty"):
        assert res_by_name[unmatched_name].decision == "UNMATCHED"

    # 4. Verify Updated_Product_Details.xlsx preserves every non-target cell exactly
    assert summary.output_product_path is not None and summary.output_product_path.exists()
    orig_wb, _ = load_openpyxl_workbook(REAL_PRODUCT, data_only=False)
    upd_wb = openpyxl.load_workbook(summary.output_product_path, data_only=False)
    orig_ws = orig_wb["Products"]
    upd_ws = upd_wb["Products"]

    assert upd_ws.max_row == orig_ws.max_row
    assert upd_ws.max_column == orig_ws.max_column

    modified_rows = {89, 517, 522, 527}
    updated_cols = {5, 6, 7}  # 1-based columns: E=price, F=mrp_price, G=stock
    for r in range(1, orig_ws.max_row + 1):
        for c in range(1, orig_ws.max_column + 1):
            if r in modified_rows and c in updated_cols:
                continue
            assert upd_ws.cell(r, c).value == orig_ws.cell(r, c).value

    # 5. Verify Reconciliation_Report.xlsx has all 5 tabs populated cleanly
    assert summary.output_report_path is not None and summary.output_report_path.exists()
    rep_wb = openpyxl.load_workbook(summary.output_report_path)
    assert rep_wb.sheetnames == [
        "Summary",
        "Auto_Updated",
        "Flagged_For_Review",
        "Unmatched_Products",
        "Data_Quality_Issues",
    ]
    assert rep_wb["Auto_Updated"].max_row == 5  # 1 header + 4 rows
    assert rep_wb["Flagged_For_Review"].max_row == 2  # 1 header + 1 row
    assert rep_wb["Unmatched_Products"].max_row == 5  # 1 header + 4 rows


def test_streamlit_ui_sync_and_manual_review_apptest():
    if not REAL_PRODUCT.exists() or not REAL_FARMER.exists():
        pytest.skip("Real assignment Excel files not present")

    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert not at.exception

    # Default UI sync uses local embeddings and built-in assignment files
    at.button[0].click().run()

    assert not at.exception
    assert [(m.label, m.value) for m in at.metric] == [
        ("Catalog SKUs", "814"),
        ("Farmer items", "9"),
        ("Auto-matched", "4"),
        ("Manual review", "1"),
        ("Unmatched", "4"),
    ]
    assert len(at.dataframe[0].value) == 4  # Auto-matched updates
    assert len(at.dataframe[1].value) == 4  # Unmatched products
    assert len(at.dataframe[2].value) == 5  # Data quality issues

    # Resolve flagged Rose Apple item via dropdown and confirm cached export updates cleanly
    rose_box = at.selectbox(key="rev_Rose Apple")
    rose_box.select(rose_box.options[1]).run()
    assert not at.exception
    assert "export_cache" in at.session_state
    assert at.session_state["export_cache"]["key"][2] == (("Rose Apple", 68),)
