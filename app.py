"""Interactive Streamlit Human-in-the-Loop catalog synchronization dashboard."""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import streamlit as st

from main import run_sync
from src.models import CatalogItem, SyncSummary, load_config
from src.updater import (
    apply_manual_overrides,
    write_reconciliation_report,
    write_updated_product_excel,
)


st.set_page_config(
    page_title="Sudh Desi AI Catalog Sync",
    page_icon=":material/inventory_2:",
    layout="wide",
)


@st.cache_data(ttl="1h")
def _load_cached_config() -> dict[str, Any]:
    """Load YAML configuration once per hour across script reruns."""
    return load_config()


def _get_export_workbooks(
    run_id: int,
    summary: SyncSummary,
    matcher: Any,
    manual_overrides: dict[str, Optional[CatalogItem]],
    product_source_bytes: bytes,
    product_source_name: str,
    cfg: dict[str, Any],
) -> tuple[bytes, bytes]:
    """Build or retrieve cached Excel deliverables for the current manual-review state."""
    override_sig = tuple(
        sorted(
            (fname, item.row_idx if item is not None else None)
            for fname, item in manual_overrides.items()
        )
    )
    cache_key = (run_id, cfg["stock_update"]["mode"], override_sig)
    cached = st.session_state.get("export_cache")
    if cached and cached.get("key") == cache_key:
        return cached["product_bytes"], cached["report_bytes"]

    with tempfile.TemporaryDirectory() as dl_dir:
        dl_path = Path(dl_dir)
        src_p = dl_path / product_source_name
        src_p.write_bytes(product_source_bytes)

        # Apply HITL selections onto a copy so changing dropdowns stays reversible
        export_summary = copy.deepcopy(summary)
        if manual_overrides:
            apply_manual_overrides(export_summary, manual_overrides, matcher)

        out_prod = write_updated_product_excel(
            src_p, dl_path / "Updated_Product_Details.xlsx", export_summary.results, cfg
        )
        out_rep = write_reconciliation_report(
            dl_path / "Reconciliation_Report.xlsx", export_summary, cfg
        )
        prod_bytes = out_prod.read_bytes()
        rep_bytes = out_rep.read_bytes()

    st.session_state["export_cache"] = {
        "key": cache_key,
        "product_bytes": prod_bytes,
        "report_bytes": rep_bytes,
    }
    return prod_bytes, rep_bytes


st.title("Sudh Desi — AI catalog & inventory sync", anchor=False)
st.caption(
    "Hybrid lexical and semantic entity matching with pack-size guardrails, "
    "Human-in-the-Loop ambiguity review, and cell-preserving Excel updates."
)

with st.sidebar:
    st.header("Configuration")
    stock_mode = st.selectbox(
        "Stock increment rule",
        options=["count_of_pack", "delivered_qty"],
        index=0,
        help="count_of_pack adds Delivered Qnty / Pack Size (recommended for SKU pack stock).",
    )
    use_embeddings = st.checkbox("Use local semantic embeddings", value=True)
    use_llm = st.checkbox(
        "Escalate flagged items to LLM",
        value=False,
        help="Requires GEMINI_API_KEY or OPENAI_API_KEY in environment.",
    )
    use_sample = st.checkbox("Use built-in assignment files", value=True)

prod_file = None
farm_file = None
if not use_sample:
    with st.container(border=True):
        c1, c2 = st.columns(2)
        with c1:
            prod_file = st.file_uploader("Upload Product Details Excel", type=["xls", "xlsx"])
        with c2:
            farm_file = st.file_uploader("Upload Farmer Extract Excel", type=["xls", "xlsx"])

if st.button("Run catalog sync", type="primary", icon=":material/sync:"):
    with st.spinner("Loading workbooks and running multi-stage AI matcher..."):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            if use_sample:
                p_path = Path("assignment_data/Product Details XL.xls")
                f_path = Path("assignment_data/Farmer Extract XL.xls")
            else:
                if not prod_file or not farm_file:
                    st.error("Please upload both Excel files first.", icon=":material/warning:")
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
            st.session_state["sync_run_id"] = st.session_state.get("sync_run_id", 0) + 1
            st.session_state["sync_summary"] = summary
            st.session_state["sync_matcher"] = matcher
            st.session_state["product_source_bytes"] = p_path.read_bytes()
            st.session_state["product_source_name"] = p_path.name
            st.session_state["stock_mode"] = stock_mode
            st.session_state.pop("export_cache", None)
    st.toast("Catalog sync complete.", icon=":material/check_circle:")

if "sync_summary" in st.session_state:
    summary: SyncSummary = st.session_state["sync_summary"]
    matcher = st.session_state["sync_matcher"]
    cfg = copy.deepcopy(_load_cached_config())
    cfg["stock_update"]["mode"] = st.session_state.get("stock_mode", "count_of_pack")

    auto_rows = [r for r in summary.results if r.decision == "AUTO_MATCHED"]
    rev_rows = [r for r in summary.results if r.decision == "AMBIGUOUS_REVIEW"]
    unm_rows = [r for r in summary.results if r.decision == "UNMATCHED"]

    with st.container(horizontal=True):
        st.metric("Catalog SKUs", len(summary.catalog_items), border=True, icon=":material/inventory_2:")
        st.metric("Farmer items", len(summary.farmer_items), border=True, icon=":material/shopping_basket:")
        st.metric("Auto-matched", len(auto_rows), border=True, icon=":material/check_circle:")
        st.metric("Manual review", len(rev_rows), border=True, icon=":material/rate_review:")
        st.metric("Unmatched", len(unm_rows), border=True, icon=":material/help:")

    tab_auto, tab_review, tab_unmatched, tab_issues = st.tabs(
        [
            ":material/check_circle: Auto-matched updates",
            ":material/rate_review: Manual review queue",
            ":material/help: Unmatched products",
            ":material/warning: Data quality issues",
        ]
    )

    with tab_auto:
        if auto_rows:
            auto_df = pd.DataFrame(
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
            )
            st.dataframe(
                auto_df,
                hide_index=True,
                column_config={
                    "Catalog Row": st.column_config.NumberColumn("Catalog Row", format="%d"),
                    "Confidence": st.column_config.ProgressColumn(
                        "Confidence", min_value=0.0, max_value=1.0, format="%.2f"
                    ),
                },
                alt="Auto-matched catalog price and stock updates",
            )
        else:
            st.caption("No auto-matched rows.")

    manual_overrides: dict[str, Optional[CatalogItem]] = {}
    with tab_review:
        if not rev_rows:
            st.success("No ambiguous items require manual review.", icon=":material/check_circle:")
        else:
            st.caption("Select the intended catalog SKU below (or keep unmatched) before downloading:")
            for r in rev_rows:
                f = r.farmer_item
                with st.expander(
                    f"{f.product_name} | Pack: {f.pack_size} {f.unit} | Sale: ₹{f.sale_price} | MRP: ₹{f.mrp}",
                    expanded=True,
                    icon=":material/rate_review:",
                ):
                    st.warning(r.reason, icon=":material/warning:")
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
            unm_df = pd.DataFrame(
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
            )
            st.dataframe(
                unm_df,
                hide_index=True,
                alt="Unmatched farmer products with closest candidate scores",
            )
        else:
            st.caption("All Farmer items matched.")

    with tab_issues:
        issues_df = pd.DataFrame(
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
        )
        st.dataframe(
            issues_df,
            hide_index=True,
            alt="Data quality and file-hygiene log from workbook ingestion",
        )

    prod_bytes, rep_bytes = _get_export_workbooks(
        run_id=st.session_state.get("sync_run_id", 1),
        summary=summary,
        matcher=matcher,
        manual_overrides=manual_overrides,
        product_source_bytes=st.session_state["product_source_bytes"],
        product_source_name=st.session_state["product_source_name"],
        cfg=cfg,
    )

    with st.container(border=True):
        st.subheader("Export deliverables", anchor=False, icon=":material/download:")
        st.caption("Downloads include any manual SKU approvals selected above.")
        with st.container(horizontal=True):
            st.download_button(
                "Download updated product Excel (.xlsx)",
                data=prod_bytes,
                file_name="Updated_Product_Details.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                icon=":material/download:",
                on_click="ignore",
            )
            st.download_button(
                "Download reconciliation report (.xlsx)",
                data=rep_bytes,
                file_name="Reconciliation_Report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                icon=":material/assignment:",
                on_click="ignore",
            )
