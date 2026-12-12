"""CLI entry point and reusable pipeline orchestrator for Sudh Desi catalog sync."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Optional

from src.loader import load_catalog, load_farmer_extract
from src.matcher import HybridCatalogMatcher
from src.models import DataIssue, SyncSummary, load_config
from src.updater import write_reconciliation_report, write_updated_product_excel


def run_sync(
    product_path: Path | str,
    farmer_path: Path | str,
    output_dir: Path | str = "output",
    config_path: Optional[Path | str] = None,
    stock_mode: Optional[str] = None,
    use_embeddings: Optional[bool] = None,
    use_llm: Optional[bool] = None,
    dry_run: bool = False,
) -> tuple[SyncSummary, HybridCatalogMatcher]:
    """Execute end-to-end ingestion, matching, and optional Excel export."""
    cfg = load_config(config_path)
    if stock_mode:
        cfg["stock_update"]["mode"] = stock_mode
    if use_embeddings is not None:
        cfg["matching"]["use_embeddings"] = use_embeddings
    if use_llm is not None:
        cfg["llm_cascade"]["enabled"] = use_llm

    p_path = Path(product_path)
    f_path = Path(farmer_path)
    out_dir = Path(output_dir)

    issues: list[DataIssue] = []
    catalog_items, cat_fmt = load_catalog(p_path, cfg, issues)
    farmer_items, frm_fmt = load_farmer_extract(f_path, cfg, issues)

    detected_formats = {p_path.name: cat_fmt, f_path.name: frm_fmt}
    for fname, fmt in detected_formats.items():
        if fname.lower().endswith(".xls") and fmt == "ooxml_xlsx":
            issues.append(
                DataIssue(
                    source_file=fname,
                    row_idx=None,
                    severity="INFO",
                    issue_type="extension_format_mismatch",
                    details=(
                        f"'{fname}' carries a .xls extension but has an OOXML (.xlsx) signature; "
                        "loaded safely via magic-byte detection."
                    ),
                )
            )

    matcher = HybridCatalogMatcher(catalog_items, cfg)
    results = matcher.match_all(farmer_items)

    summary = SyncSummary(
        catalog_items=catalog_items,
        farmer_items=farmer_items,
        results=results,
        issues=issues,
        detected_formats=detected_formats,
    )

    if not dry_run:
        out_product = out_dir / "Updated_Product_Details.xlsx"
        out_report = out_dir / "Reconciliation_Report.xlsx"
        summary.output_product_path = write_updated_product_excel(p_path, out_product, results, cfg)
        summary.output_report_path = write_reconciliation_report(out_report, summary, cfg)

    return summary, matcher


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automated AI Catalog Synchronization: Farmer Extract -> Product Excel"
    )
    parser.add_argument(
        "--product",
        default="assignment_data/Product Details XL.xls",
        help="Path to existing Product Details Excel file",
    )
    parser.add_argument(
        "--farmer",
        default="assignment_data/Farmer Extract XL.xls",
        help="Path to Farmer Extract Excel file",
    )
    parser.add_argument(
        "--out-dir",
        default="output",
        help="Directory where Updated_Product_Details.xlsx and Reconciliation_Report.xlsx are saved",
    )
    parser.add_argument("--config", default=None, help="Optional path to custom config.yaml")
    parser.add_argument(
        "--stock-mode",
        choices=["count_of_pack", "delivered_qty"],
        default=None,
        help="Override stock increment mode (default from config.yaml: count_of_pack)",
    )
    parser.add_argument(
        "--no-embeddings",
        action="store_true",
        help="Run fast lexical + TF-IDF mode without loading dense sentence embeddings",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Escalate ambiguous/flagged candidates to Gemini or OpenAI (requires API key)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run matching and print reconciliation summary without writing Excel outputs",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    summary, _ = run_sync(
        product_path=args.product,
        farmer_path=args.farmer,
        output_dir=args.out_dir,
        config_path=args.config,
        stock_mode=args.stock_mode,
        use_embeddings=False if args.no_embeddings else None,
        use_llm=True if args.use_llm else None,
        dry_run=args.dry_run,
    )

    auto = [r for r in summary.results if r.decision == "AUTO_MATCHED"]
    rev = [r for r in summary.results if r.decision == "AMBIGUOUS_REVIEW"]
    unm = [r for r in summary.results if r.decision == "UNMATCHED"]

    print("\n=== Sudh Desi Catalog Sync Summary ===")
    print(f"Catalog SKUs loaded : {len(summary.catalog_items)}")
    print(f"Farmer items parsed : {len(summary.farmer_items)}")
    print(f"Auto-matched        : {len(auto)}")
    print(f"Flagged for review  : {len(rev)}")
    print(f"Unmatched products  : {len(unm)}")
    print(f"Data quality notes  : {len(summary.issues)}")

    for r in summary.results:
        f = r.farmer_item
        if r.decision == "AUTO_MATCHED" and r.matched_item:
            print(
                f"  [AUTO] {f.product_name} -> {r.matched_item.display_label} "
                f"| Sale: {r.matched_item.price}->{r.new_price}, "
                f"MRP: {r.matched_item.mrp_price}->{r.new_mrp}, "
                f"Stock: {r.matched_item.stock}+{r.stock_delta}={r.new_stock}"
            )
        elif r.decision == "AMBIGUOUS_REVIEW":
            print(f"  [REVIEW] {f.product_name} | {r.reason}")
        else:
            print(f"  [UNMATCHED] {f.product_name} | {r.reason}")

    if summary.output_product_path:
        print(f"\nUpdated Product Excel : {summary.output_product_path}")
        print(f"Reconciliation Report : {summary.output_report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
