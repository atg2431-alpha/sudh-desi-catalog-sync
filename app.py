"""Interactive Streamlit Human-in-the-Loop catalog synchronization dashboard."""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd
import streamlit as st

from main import run_sync
from src.models import CatalogItem, load_config
from src.updater import apply_manual_overrides, write_reconciliation_report, write_updated_product_excel


st.set_page_config(page_title="Sudh Desi AI Catalog Sync", layout="wide")
st.title("Sudh Desi — AI Catalog & Inventory Sync")
st.caption(
    "Hybrid lexical + semantic entity matching with pack-size guardrails, "
    "Human-in-the-Loop ambiguity review, and cell-preserving Excel updates."
)

with st.sidebar:
    st.header("Configuration")
    stock_mode = st.selectbox(
        "Stock Increment Rule",
        options=["count_of_pack", "delivered_qty"],
        index=0,
        help="count_of_pack adds Delivered Qnty / Pack Size (recommended for SKU pack stock).",
    )
    use_embeddings = st.checkbox("Use Local Semantic Embeddings", value=True)
    use_llm = st.checkbox(
        "Escalate Flagged Items to LLM",
        value=False,
        help="Requires GEMINI_API_KEY or OPENAI_API_KEY in environment.",
    )
    use_sample = st.checkbox("Use Built-In Assignment Files", value=True)

prod_file = None
farm_file = None
if not use_sample:
    c1, c2 = st.columns(2)
    with c1:
        prod_file = st.file_uploader("Upload Product Details Excel", type=["xls", "xlsx"])
    with c2:
        farm_file = st.file_uploader("Upload Farmer Extract Excel", type=["xls", "xlsx"])

if st.button("Run Catalog Sync", type="primary"):
    with st.spinner("Loading workbooks and running multi-stage AI matcher..."):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            if use_sample:
                p_path = Path("assignment_data/Product Details XL.xls")
                f_path = Path("assignment_data/Farmer Extract XL.xls")
            else:
                if not prod_file or not farm_file:
                    st.error("Please upload both Excel files first.")
                    st.stop()
                p_path = tmp_path / prod_file.name
                f_path = tmp_path / farm_file.name
                p_path.write_bytes(prod_file.getvalue())
                f_path.write_bytes(farm_file.getvalue())

            summary, matcher = run_sync(
                product_path=p_path,
                farmer_path=f_path,
                output_dir=tmp_path / "out",
                stock_mode=stock_mode,
                use_embeddings=use_embeddings,
                use_llm=use_llm,
                dry_run=True,
            )
            st.session_state["sync_summary"] = summary
            st.session_state["sync_matcher"] = matcher
            st.session_state["product_source_bytes"] = p_path.read_bytes()
            st.session_state["product_source_name"] = p_path.name
            st.session_state["stock_mode"] = stock_mode

if "sync_summary" in st.session_state:
    summary = st.session_state["sync_summary"]
    matcher = st.session_state["sync_matcher"]
    cfg = load_config()
    cfg["stock_update"]["mode"] = st.session_state.get("stock_mode", "count_of_pack")

    auto_rows = [r for r in summary.results if r.decision == "AUTO_MATCHED"]
    rev_rows = [r for r in summary.results if r.decision == "AMBIGUOUS_REVIEW"]
    unm_rows = [r for r in summary.results if r.decision == "UNMATCHED"]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Catalog SKUs", len(summary.catalog_items))
    k2.metric("Farmer Items", len(summary.farmer_items))
    k3.metric("Auto-Matched", len(auto_rows))
    k4.metric("Manual Review", len(rev_rows))
    k5.metric("Unmatched", len(unm_rows))

    tab_auto, tab_review, tab_unmatched, tab_issues = st.tabs(
        ["Auto-Matched Updates", "Manual Review Queue", "Unmatched Products", "Data Quality Issues"]
    )

    with tab_auto:
        if auto_rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Farmer Product": r.farmer_item.product_name,
                            "Catalog Row": r.matched_item.row_idx,
                            "Catalog SKU": r.matched_item.display_label,
                            "Sale Price": f"{r.matched_item.price} -> {r.new_price}",
                            "MRP": f"{r.matched_item.mrp_price} -> {r.new_mrp}",
                            "Stock": f"{r.matched_item.stock} + {r.stock_delta} = {r.new_stock}",
                            "Confidence": round(r.confidence, 3),
                            "Explanation": r.reason,
                        }
                        for r in auto_rows
                        if r.matched_item is not None
                    ]
                ),
                use_container_width=True,
            )
        else:
            st.info("No auto-matched rows.")

    manual_overrides: dict[str, Optional[CatalogItem]] = {}
    with tab_review:
        if not rev_rows:
            st.success("No ambiguous items require manual review!")
        else:
            st.write("Select the intended catalog SKU below (or leave unmatched) before downloading:")
            for r in rev_rows:
                f = r.farmer_item
                with st.expander(
                    f"{f.product_name} | Pack: {f.pack_size} {f.unit} | Sale: ₹{f.sale_price} | MRP: ₹{f.mrp}",
                    expanded=True,
                ):
                    st.warning(r.reason)
                    options = ["Keep Unmatched / Defer"] + [
                        f"Row {c.catalog_item.row_idx} | {c.catalog_item.display_label} | ₹{c.catalog_item.price} | score={c.final_score:.2f}"
                        for c in r.candidates
                    ]
                    choice = st.selectbox(
                        f"Resolve '{f.product_name}'",
                        options=options,
                        key=f"rev_{f.product_name}",
                    )
                    if choice != "Keep Unmatched / Defer":
                        idx = options.index(choice) - 1
                        manual_overrides[f.product_name] = r.candidates[idx].catalog_item

    with tab_unmatched:
        if unm_rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Farmer Product": r.farmer_item.product_name,
                            "Category": r.farmer_item.category,
                            "Delivered": f"{r.farmer_item.delivered_qty} {r.farmer_item.unit}",
                            "Pack Size": r.farmer_item.pack_size,
                            "Sale / MRP": f"₹{r.farmer_item.sale_price} / ₹{r.farmer_item.mrp}",
                            "Closest Candidate": (
                                f"{r.candidates[0].catalog_item.display_label} ({r.candidates[0].final_score:.2f})"
                                if r.candidates
                                else ""
                            ),
                            "Reason": r.reason,
                        }
                        for r in unm_rows
                    ]
                ),
                use_container_width=True,
            )
        else:
            st.info("All Farmer items matched!")

    with tab_issues:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "File": i.source_file,
                        "Row": i.row_idx,
                        "Severity": i.severity,
                        "Type": i.issue_type,
                        "Details": i.details,
                    }
                    for i in summary.issues
                ]
            ),
            use_container_width=True,
        )

    st.divider()
    with tempfile.TemporaryDirectory() as dl_dir:
        dl_path = Path(dl_dir)
        src_p = dl_path / st.session_state["product_source_name"]
        src_p.write_bytes(st.session_state["product_source_bytes"])

        # Apply any HITL manual selections onto a copy so changing dropdowns stays reversible
        export_summary = copy.deepcopy(summary)
        if manual_overrides:
            apply_manual_overrides(export_summary, manual_overrides, matcher)

        out_prod = write_updated_product_excel(
            src_p, dl_path / "Updated_Product_Details.xlsx", export_summary.results, cfg
        )
        out_rep = write_reconciliation_report(
            dl_path / "Reconciliation_Report.xlsx", export_summary, cfg
        )

        d1, d2 = st.columns(2)
        with d1:
            st.download_button(
                "Download Updated Product Excel (.xlsx)",
                data=out_prod.read_bytes(),
                file_name="Updated_Product_Details.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )
        with d2:
            st.download_button(
                "Download Reconciliation Report (.xlsx)",
                data=out_rep.read_bytes(),
                file_name="Reconciliation_Report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
