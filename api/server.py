"""FastAPI backend exposing Inventory Explorer (pandas + openpyxl) and AI Farmer Sync."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import importlib.util
import io
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Any, Literal, Optional
import uuid

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
import pandas as pd
from pydantic import BaseModel

from api.db import PostgresStore
from main import run_sync
from src.loader import _get_sheet_and_col_map, load_catalog, load_openpyxl_workbook
from src.matcher import HybridCatalogMatcher
from src.models import CatalogItem, DataIssue, SyncSummary, load_config
from src.updater import (
    _clean_excel_num,
    apply_manual_overrides,
    write_reconciliation_report,
    write_updated_product_excel,
)


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PRODUCT_PATH = ROOT_DIR / "assignment_data" / "Product Details XL.xls"
DEFAULT_FARMER_PATH = ROOT_DIR / "assignment_data" / "Farmer Extract XL.xls"
_DEVANAGARI_SEGMENT_RE = re.compile(r"[\u0900-\u097F][\u0900-\u097F\s\-/]*")


def _extract_hindi_hint(*texts: str) -> str:
    for text in texts:
        m = _DEVANAGARI_SEGMENT_RE.search(text or "")
        if m:
            return m.group(0).strip()
    return ""


def _serialize_catalog_item(item: CatalogItem) -> dict[str, Any]:
    norm_size = ""
    if item.canonical_qty is not None and item.canonical_unit:
        norm_size = f"{item.canonical_qty:g} {item.canonical_unit}"
    return {
        "row_idx": item.row_idx,
        "product_id": item.product_id,
        "item_code": item.item_code,
        "parent_product_name": item.parent_name,
        "child_product_name": item.child_name,
        "hindi_alias": _extract_hindi_hint(item.parent_name, item.child_name),
        "english_alias": item.clean_name or item.parent_name,
        "category": item.category,
        "sub_category": item.subcategory,
        "quantity": item.quantity if item.quantity is not None else 0,
        "unit": item.unit,
        "normalized_size": norm_size,
        "price": item.price if item.price is not None else 0,
        "mrp_price": item.mrp_price if item.mrp_price is not None else 0,
        "stock": item.stock if item.stock is not None else 0,
        "status": item.status or "Enabled",
        "product_type": item.product_type or "child_product",
        "brand": item.brand,
    }


def _catalog_to_dataframe(items: list[CatalogItem]) -> pd.DataFrame:
    rows = [_serialize_catalog_item(it) for it in items]
    if not rows:
        return pd.DataFrame(
            columns=[
                "row_idx",
                "product_id",
                "item_code",
                "parent_product_name",
                "child_product_name",
                "hindi_alias",
                "english_alias",
                "category",
                "sub_category",
                "quantity",
                "unit",
                "normalized_size",
                "price",
                "mrp_price",
                "stock",
                "status",
                "product_type",
                "brand",
            ]
        )
    return pd.DataFrame(rows)


class InventoryFiltersModel(BaseModel):
    search: str = ""
    categories: list[str] = []
    subCategories: list[str] = []
    includeArchived: bool = False
    brands: list[str] = []
    productTypes: list[str] = []
    units: list[str] = []
    stockTiers: list[Literal["out", "low", "healthy", "unlimited"]] = []
    minPrice: Optional[float] = None
    maxPrice: Optional[float] = None
    preset: str = "All Active"


class CatalogPatchItem(BaseModel):
    row_idx: Optional[int] = None
    product_id: str
    price: Optional[float] = None
    mrp_price: Optional[float] = None
    stock: Optional[float] = None
    status: Optional[str] = None


class MutateInventoryRequest(BaseModel):
    items: list[CatalogPatchItem]
    edit_mode: bool = False


class ExportInventoryRequest(BaseModel):
    format: Literal["csv", "xlsx"] = "xlsx"
    scope: Literal["filtered", "master"] = "filtered"
    row_indices: Optional[list[int]] = None


class ResolveSyncRequest(BaseModel):
    farmer_product: str
    catalog_row: Optional[int] = None


class ApplySyncRequest(BaseModel):
    edit_mode: bool = False


@dataclass
class SyncRunRecord:
    run_id: str
    product_bytes: bytes
    product_filename: str
    config: dict[str, Any]
    base_summary: SyncSummary
    matcher: Any
    manual_selections: dict[str, Optional[CatalogItem]] = field(default_factory=dict)
    applied_to_inventory: bool = False

    def build_effective_summary(self) -> SyncSummary:
        effective = copy.deepcopy(self.base_summary)
        if self.manual_selections:
            apply_manual_overrides(effective, self.manual_selections, self.matcher)
        return effective


def _embeddings_available_by_config(config: dict[str, Any]) -> bool:
    env_flag = os.getenv("USE_EMBEDDINGS", "").strip().lower()
    if env_flag in {"0", "false", "no", "off"}:
        return False
    if importlib.util.find_spec("sentence_transformers") is None:
        return False
    return bool(config.get("matching", {}).get("use_embeddings", True))


class AppState:
    def __init__(self, database_url: Optional[str] = None) -> None:
        self.config: dict[str, Any] = load_config()
        self.config["matching"]["use_embeddings"] = _embeddings_available_by_config(self.config)
        self.store = PostgresStore(database_url=database_url)
        self.catalog_filename: str = DEFAULT_PRODUCT_PATH.name
        self.catalog_bytes: bytes = b""
        self.catalog_items: list[CatalogItem] = []
        self.catalog_issues: list[DataIssue] = []
        self.pending_status_edits: dict[int, str] = {}
        self.pending_numeric_edits: dict[int, dict[str, Optional[float]]] = {}
        self.sync_runs: dict[str, SyncRunRecord] = {}
        self._db_hydrated: bool = not self.store.enabled
        self.load_initial_catalog()

    def load_initial_catalog(self) -> None:
        if self.store.enabled:
            for attempt in range(5):
                try:
                    ws = self.store.load_workspace(1)
                    if ws is not None:
                        self.catalog_filename = ws["filename"]
                        self.catalog_bytes = ws["workbook_bytes"]
                        self.catalog_items = ws["items"]
                        self.catalog_issues = ws["issues"]
                        self.pending_numeric_edits = ws["pending_numeric_edits"]
                        self.pending_status_edits = ws["pending_status_edits"]
                        self._db_hydrated = True
                        return
                    self._db_hydrated = True
                    self.load_default_catalog(save_to_db=True)
                    return
                except Exception:
                    if attempt < 4:
                        time.sleep(1.5)
            # Fallback in-memory without overwriting existing Postgres rows if DB is temporarily unreachable
            self.load_default_catalog(save_to_db=False)
            return
        self.load_default_catalog(save_to_db=False)

    def ensure_db_hydrated(self) -> None:
        if self.store.enabled and not self._db_hydrated:
            ws = self.store.load_workspace(1)
            if ws is not None:
                self.catalog_filename = ws["filename"]
                self.catalog_bytes = ws["workbook_bytes"]
                self.catalog_items = ws["items"]
                self.catalog_issues = ws["issues"]
                self.pending_numeric_edits = ws["pending_numeric_edits"]
                self.pending_status_edits = ws["pending_status_edits"]
            self._db_hydrated = True

    def load_catalog_bytes(
        self, raw_bytes: bytes, filename: str, save_to_db: bool = True
    ) -> list[DataIssue]:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir) / filename
            tmp_path.write_bytes(raw_bytes)
            issues: list[DataIssue] = []
            items, _ = load_catalog(tmp_path, self.config, issues)
        self.catalog_bytes = raw_bytes
        self.catalog_filename = filename
        self.catalog_items = items
        self.catalog_issues = issues
        self.pending_status_edits.clear()
        self.pending_numeric_edits.clear()
        if save_to_db and self.store.enabled:
            self.store.save_workspace(filename, raw_bytes, items, issues)
            self._db_hydrated = True
        return issues

    def load_default_catalog(self, save_to_db: bool = True) -> None:
        if DEFAULT_PRODUCT_PATH.exists():
            self.load_catalog_bytes(
                DEFAULT_PRODUCT_PATH.read_bytes(),
                DEFAULT_PRODUCT_PATH.name,
                save_to_db=save_to_db,
            )

    def get_sync_run(self, run_id: str) -> Optional[SyncRunRecord]:
        record = self.sync_runs.get(run_id)
        if record is not None or not self.store.enabled:
            return record
        loaded = self.store.load_sync_run(run_id, load_catalog)
        if loaded is None:
            return None
        cfg = copy.deepcopy(loaded["config"])
        cfg.setdefault("matching", {})["use_embeddings"] = False
        matcher = HybridCatalogMatcher(loaded["base_summary"].catalog_items, cfg)
        record = SyncRunRecord(
            run_id=loaded["run_id"],
            product_bytes=loaded["product_bytes"],
            product_filename=loaded["product_filename"],
            config=loaded["config"],
            base_summary=loaded["base_summary"],
            matcher=matcher,
            manual_selections=loaded["manual_selections"],
            applied_to_inventory=loaded["applied_to_inventory"],
        )
        self.sync_runs[run_id] = record
        return record

    def build_master_workbook_bytes(self) -> bytes:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            src_path = tmp_dir / self.catalog_filename
            src_path.write_bytes(self.catalog_bytes)
            wb, _ = load_openpyxl_workbook(src_path, data_only=False)
            col_cfg = self.config["columns"]["catalog"]
            ws, col_map = _get_sheet_and_col_map(
                wb, col_cfg["sheet_name"], col_cfg, self.catalog_filename
            )
            price_col = col_map["price"] + 1
            mrp_col = col_map["mrp_price"] + 1
            stock_col = col_map["stock"] + 1
            status_col = col_map["status"] + 1

            for row_idx, vals in self.pending_numeric_edits.items():
                if vals.get("price") is not None:
                    ws.cell(row=row_idx, column=price_col).value = _clean_excel_num(vals["price"])
                if vals.get("mrp_price") is not None:
                    ws.cell(row=row_idx, column=mrp_col).value = _clean_excel_num(vals["mrp_price"])
                if vals.get("stock") is not None:
                    ws.cell(row=row_idx, column=stock_col).value = _clean_excel_num(vals["stock"])
            for row_idx, status_val in self.pending_status_edits.items():
                ws.cell(row=row_idx, column=status_col).value = status_val

            buf = io.BytesIO()
            wb.save(buf)
            return buf.getvalue()


state = AppState()

app = FastAPI(
    title="Sudh Desi Operations Hub API",
    version="1.0.0",
    description="Pandas/OpenPyXL Inventory Explorer and AI Farmer Extract Catalog Sync API.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _serialize_sync_record(record: SyncRunRecord) -> dict[str, Any]:
    summary = record.build_effective_summary()
    updates = []
    reviews = []
    unmatched = []

    for res in summary.results:
        f = res.farmer_item
        if res.decision == "AUTO_MATCHED" and res.matched_item is not None:
            m = res.matched_item
            updates.append(
                {
                    "id": f.product_name,
                    "farmerProduct": f.product_name,
                    "catalogRow": m.row_idx,
                    "catalogSku": m.display_label,
                    "oldPrice": m.price if m.price is not None else 0,
                    "newPrice": res.new_price if res.new_price is not None else (m.price or 0),
                    "oldMrp": m.mrp_price if m.mrp_price is not None else 0,
                    "newMrp": res.new_mrp if res.new_mrp is not None else (m.mrp_price or 0),
                    "oldStock": m.stock if m.stock is not None else 0,
                    "stockDelta": res.stock_delta if res.stock_delta is not None else 0,
                    "newStock": res.new_stock if res.new_stock is not None else (m.stock or 0),
                    "confidence": round(res.confidence, 3),
                    "explanation": res.reason,
                }
            )
        elif res.decision == "AMBIGUOUS_REVIEW":
            reviews.append(
                {
                    "id": f.product_name,
                    "farmerProduct": f.product_name,
                    "quantity": f"{f.pack_size or ''} {f.unit}".strip(),
                    "salePrice": f.sale_price if f.sale_price is not None else 0,
                    "mrp": f.mrp if f.mrp is not None else 0,
                    "reason": res.reason,
                    "candidates": [{"label": "Keep Unmatched / Defer", "row": None, "product_id": None}]
                    + [
                        {
                            "label": (
                                f"Row {c.catalog_item.row_idx} | {c.catalog_item.display_label} | "
                                f"₹{c.catalog_item.price} | score={c.final_score:.2f}"
                            ),
                            "row": c.catalog_item.row_idx,
                            "product_id": c.catalog_item.product_id,
                        }
                        for c in res.candidates
                    ],
                    "resolved": None,
                    "resolvedRow": None,
                }
            )
        else:
            closest = ""
            score = 0.0
            if res.candidates:
                c0 = res.candidates[0]
                closest = f"{c0.catalog_item.display_label} ({c0.final_score:.2f})"
                score = round(c0.final_score, 3)
            unmatched.append(
                {
                    "product": f.product_name,
                    "category": f.category,
                    "delivered": f"{f.delivered_qty} {f.unit}".strip(),
                    "packSize": str(f.pack_size or ""),
                    "saleMrp": f"₹{f.sale_price} / ₹{f.mrp}",
                    "closestCandidate": closest,
                    "score": score,
                    "reason": res.reason,
                }
            )

    # Also keep any manually resolved items visible in reviews with resolved metadata if user wants to change mind
    for fname, chosen in record.manual_selections.items():
        base_match = next(
            (r for r in record.base_summary.results if r.farmer_item.product_name == fname),
            None,
        )
        if base_match and base_match.decision == "AMBIGUOUS_REVIEW" and chosen is not None:
            f = base_match.farmer_item
            reviews.append(
                {
                    "id": f.product_name,
                    "farmerProduct": f.product_name,
                    "quantity": f"{f.pack_size or ''} {f.unit}".strip(),
                    "salePrice": f.sale_price if f.sale_price is not None else 0,
                    "mrp": f.mrp if f.mrp is not None else 0,
                    "reason": base_match.reason,
                    "candidates": [{"label": "Keep Unmatched / Defer", "row": None, "product_id": None}]
                    + [
                        {
                            "label": (
                                f"Row {c.catalog_item.row_idx} | {c.catalog_item.display_label} | "
                                f"₹{c.catalog_item.price} | score={c.final_score:.2f}"
                            ),
                            "row": c.catalog_item.row_idx,
                            "product_id": c.catalog_item.product_id,
                        }
                        for c in base_match.candidates
                    ],
                    "resolved": f"Row {chosen.row_idx} | {chosen.display_label}",
                    "resolvedRow": chosen.row_idx,
                }
            )

    issues = [
        {
            "severity": iss.severity,
            "file": iss.source_file,
            "row": iss.row_idx,
            "issue": iss.issue_type,
            "details": iss.details,
        }
        for iss in summary.issues
    ]

    return {
        "runId": record.run_id,
        "catalogCount": len(summary.catalog_items),
        "farmerCount": len(summary.farmer_items),
        "updates": updates,
        "reviews": reviews,
        "unmatched": unmatched,
        "issues": issues,
        "appliedToInventory": record.applied_to_inventory,
    }


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "Sudh Desi Operations Hub API", "status": "ok"}


@app.get("/api/health")
def health() -> dict[str, Any]:
    state.ensure_db_hydrated()
    return {
        "status": "ok",
        "catalog_rows": len(state.catalog_items),
        "catalog_filename": state.catalog_filename,
        "database_connected": state.store.enabled,
        "embeddings_enabled": bool(state.config["matching"].get("use_embeddings", True)),
        "llm_configured": {
            "gemini": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
            "openai": bool(os.getenv("OPENAI_API_KEY")),
        },
    }


@app.post("/api/inventory/load")
async def api_load_inventory(
    reset: bool = Query(default=False),
    file: Optional[UploadFile] = File(default=None),
) -> dict[str, Any]:
    state.ensure_db_hydrated()
    if reset or file is None and not state.catalog_items:
        state.load_default_catalog()
    elif file is not None:
        raw = await file.read()
        try:
            state.load_catalog_bytes(raw, file.filename or "Uploaded_Catalog.xlsx")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "filename": state.catalog_filename,
        "products": [_serialize_catalog_item(it) for it in state.catalog_items],
        "issues": [
            {
                "severity": i.severity,
                "file": i.source_file,
                "row": i.row_idx,
                "issue": i.issue_type,
                "details": i.details,
            }
            for i in state.catalog_issues
        ],
    }


@app.get("/api/inventory/facets")
def api_inventory_facets() -> dict[str, list[str]]:
    state.ensure_db_hydrated()
    df = _catalog_to_dataframe(state.catalog_items)
    if df.empty:
        return {"categories": [], "subCategories": [], "brands": [], "units": []}
    return {
        "categories": sorted(x for x in df["category"].dropna().unique().tolist() if x),
        "subCategories": sorted(x for x in df["sub_category"].dropna().unique().tolist() if x),
        "brands": sorted(x for x in df["brand"].dropna().unique().tolist() if x),
        "units": sorted(x for x in df["unit"].dropna().unique().tolist() if x),
    }


@app.post("/api/inventory/query")
def api_query_inventory(filters: InventoryFiltersModel) -> dict[str, Any]:
    state.ensure_db_hydrated()
    df = _catalog_to_dataframe(state.catalog_items)
    if df.empty:
        return {"products": [], "total": 0}

    mask = pd.Series(True, index=df.index)
    if not filters.includeArchived:
        mask &= (df["status"] != "Not Used") & (df["category"] != "Not Used")
    if filters.categories:
        mask &= df["category"].isin(filters.categories)
    if filters.subCategories:
        mask &= df["sub_category"].isin(filters.subCategories)
    if filters.brands:
        mask &= df["brand"].isin(filters.brands)
    if filters.productTypes:
        mask &= df["product_type"].isin(filters.productTypes)
    if filters.units:
        mask &= df["unit"].isin(filters.units)
    if filters.minPrice is not None:
        mask &= df["price"] >= filters.minPrice
    if filters.maxPrice is not None:
        mask &= df["price"] <= filters.maxPrice

    if filters.stockTiers:
        tier_mask = pd.Series(False, index=df.index)
        if "out" in filters.stockTiers:
            tier_mask |= df["stock"] <= 0
        if "low" in filters.stockTiers:
            tier_mask |= (df["stock"] > 0) & (df["stock"] <= 5)
        if "healthy" in filters.stockTiers:
            tier_mask |= (df["stock"] > 5) & (df["stock"] < 100_000)
        if "unlimited" in filters.stockTiers:
            tier_mask |= df["stock"] >= 100_000
        mask &= tier_mask

    if filters.search.strip():
        q = filters.search.strip().lower()
        joined = (
            df["parent_product_name"].astype(str)
            + " "
            + df["child_product_name"].astype(str)
            + " "
            + df["item_code"].astype(str)
            + " "
            + df["product_id"].astype(str)
            + " "
            + df["hindi_alias"].astype(str)
            + " "
            + df["english_alias"].astype(str)
        ).str.lower()
        mask &= joined.str.contains(q, regex=False)

    if filters.preset == "Out of Stock":
        mask &= df["stock"] == 0
    elif filters.preset == "Low Stock":
        mask &= (df["stock"] > 0) & (df["stock"] <= 5)
    elif filters.preset == "Discounted":
        mask &= df["price"] < df["mrp_price"]
    elif filters.preset == "Price > MRP Anomaly":
        mask &= df["price"] > df["mrp_price"]
    elif filters.preset == "Not Used + Sudh Desi Brand":
        mask &= ((df["status"] == "Not Used") | (df["category"] == "Not Used")) & (df["brand"] == "Sudh Desi")

    filtered_df = df[mask]
    return {
        "products": filtered_df.to_dict(orient="records"),
        "total": int(len(filtered_df)),
    }


@app.patch("/api/inventory/mutate")
def api_mutate_inventory(
    req: MutateInventoryRequest,
    x_edit_mode: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    allowed = req.edit_mode or (str(x_edit_mode or "").lower() == "true")
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail="Catalog is in Read-Only mode. Enable Edit Mode to save changes.",
        )

    state.ensure_db_hydrated()
    by_row = {it.row_idx: it for it in state.catalog_items}
    by_id = {it.product_id: it for it in state.catalog_items}
    updated_count = 0
    modified_items: list[CatalogItem] = []

    for patch in req.items:
        target = by_row.get(patch.row_idx) if patch.row_idx is not None else by_id.get(patch.product_id)
        if target is None:
            continue
        num_edits = state.pending_numeric_edits.setdefault(target.row_idx, {})
        if patch.price is not None:
            target.price = float(patch.price)
            num_edits["price"] = target.price
        if patch.mrp_price is not None:
            target.mrp_price = float(patch.mrp_price)
            num_edits["mrp_price"] = target.mrp_price
        if patch.stock is not None:
            target.stock = float(patch.stock)
            num_edits["stock"] = target.stock
        if patch.status is not None:
            target.status = patch.status
            state.pending_status_edits[target.row_idx] = patch.status
        modified_items.append(target)
        updated_count += 1

    if modified_items and state.store.enabled:
        state.store.update_catalog_rows(
            modified_items, state.pending_numeric_edits, state.pending_status_edits
        )

    return {
        "updated": updated_count,
        "products": [_serialize_catalog_item(it) for it in state.catalog_items],
    }


@app.post("/api/inventory/export")
def api_export_inventory(req: ExportInventoryRequest) -> Response:
    state.ensure_db_hydrated()
    if req.scope == "master" and req.format == "xlsx":
        data = state.build_master_workbook_bytes()
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="Updated_Product_Details.xlsx"'},
        )

    items = state.catalog_items
    if req.row_indices is not None:
        wanted = set(req.row_indices)
        items = [it for it in items if it.row_idx in wanted]

    df = _catalog_to_dataframe(items)
    if req.format == "csv":
        return Response(
            content=df.to_csv(index=False).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="sudh-desi-filtered-inventory.csv"'},
        )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Filtered_Inventory")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="sudh-desi-filtered-inventory.xlsx"'},
    )


@app.post("/api/sync/run")
async def api_run_sync(
    stock_mode: str = Form(default="count_of_pack"),
    use_embeddings: bool = Form(default=True),
    use_llm: bool = Form(default=False),
    use_builtin: bool = Form(default=True),
    farmer_file: Optional[UploadFile] = File(default=None),
    product_file: Optional[UploadFile] = File(default=None),
) -> dict[str, Any]:
    effective_use_embeddings = bool(
        use_embeddings and state.config["matching"].get("use_embeddings", True)
    )
    state.ensure_db_hydrated()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        if product_file is not None:
            p_bytes = await product_file.read()
            p_name = product_file.filename or "Product_Details.xlsx"
            p_path = tmp_path / p_name
            p_path.write_bytes(p_bytes)
        elif use_builtin and DEFAULT_PRODUCT_PATH.exists():
            p_bytes = DEFAULT_PRODUCT_PATH.read_bytes()
            p_name = DEFAULT_PRODUCT_PATH.name
            p_path = DEFAULT_PRODUCT_PATH
        else:
            p_bytes = state.build_master_workbook_bytes()
            p_name = state.catalog_filename
            p_path = tmp_path / p_name
            p_path.write_bytes(p_bytes)

        if use_builtin and farmer_file is None:
            f_path = DEFAULT_FARMER_PATH
        else:
            if farmer_file is None:
                raise HTTPException(status_code=400, detail="Farmer Extract file is required.")
            f_path = tmp_path / (farmer_file.filename or "Farmer_Extract.xlsx")
            f_path.write_bytes(await farmer_file.read())

        try:
            summary, matcher = run_sync(
                product_path=p_path,
                farmer_path=f_path,
                output_dir=tmp_path / "out",
                stock_mode=stock_mode,
                use_embeddings=effective_use_embeddings,
                use_llm=use_llm,
                dry_run=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = copy.deepcopy(state.config)
    cfg["stock_update"]["mode"] = stock_mode
    cfg["matching"]["use_embeddings"] = effective_use_embeddings
    cfg["llm_cascade"]["enabled"] = use_llm

    run_id = uuid.uuid4().hex[:12]
    record = SyncRunRecord(
        run_id=run_id,
        product_bytes=p_bytes,
        product_filename=p_name,
        config=cfg,
        base_summary=summary,
        matcher=matcher,
    )
    state.sync_runs[run_id] = record
    if state.store.enabled:
        state.store.save_sync_run(
            run_id=run_id,
            product_filename=p_name,
            product_bytes=p_bytes,
            config=cfg,
            base_summary=summary,
            manual_selections=record.manual_selections,
            applied_to_inventory=record.applied_to_inventory,
        )
    return _serialize_sync_record(record)


@app.post("/api/sync/{run_id}/resolve")
def api_resolve_sync(run_id: str, req: ResolveSyncRequest) -> dict[str, Any]:
    record = state.get_sync_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Sync run not found.")

    if req.catalog_row is None:
        record.manual_selections.pop(req.farmer_product, None)
    else:
        chosen = next(
            (it for it in record.base_summary.catalog_items if it.row_idx == req.catalog_row),
            None,
        )
        if chosen is None:
            raise HTTPException(status_code=404, detail=f"Catalog row {req.catalog_row} not found.")
        record.manual_selections[req.farmer_product] = chosen

    if state.store.enabled:
        state.store.update_sync_run_state(
            run_id, record.manual_selections, record.applied_to_inventory
        )

    return {"result": _serialize_sync_record(record)}


@app.post("/api/sync/{run_id}/apply")
def api_apply_sync(
    run_id: str,
    req: ApplySyncRequest,
    x_edit_mode: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    allowed = req.edit_mode or (str(x_edit_mode or "").lower() == "true")
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail="Enable Edit Mode before applying sync updates to active Inventory.",
        )

    record = state.get_sync_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Sync run not found.")

    state.ensure_db_hydrated()
    effective = record.build_effective_summary()
    by_row = {it.row_idx: it for it in state.catalog_items}
    applied = 0
    modified_items: list[CatalogItem] = []

    for res in effective.results:
        if res.decision != "AUTO_MATCHED" or res.matched_item is None:
            continue
        target = by_row.get(res.matched_item.row_idx)
        if target is None:
            continue
        num_edits = state.pending_numeric_edits.setdefault(target.row_idx, {})
        if res.new_price is not None:
            target.price = float(res.new_price)
            num_edits["price"] = target.price
        if res.new_mrp is not None:
            target.mrp_price = float(res.new_mrp)
            num_edits["mrp_price"] = target.mrp_price
        if res.new_stock is not None:
            target.stock = float(res.new_stock)
            num_edits["stock"] = target.stock
        modified_items.append(target)
        applied += 1

    record.applied_to_inventory = True
    if state.store.enabled:
        if modified_items:
            state.store.update_catalog_rows(
                modified_items, state.pending_numeric_edits, state.pending_status_edits
            )
        state.store.update_sync_run_state(
            run_id, record.manual_selections, record.applied_to_inventory
        )
    return {"applied": applied}


@app.get("/api/sync/{run_id}/download/{file_type}")
def api_download_sync_file(
    run_id: str,
    file_type: Literal["updated-product", "reconciliation-report"],
) -> Response:
    record = state.get_sync_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Sync run not found.")

    effective = record.build_effective_summary()
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        src_p = tmp_path / record.product_filename
        src_p.write_bytes(record.product_bytes)
        if file_type == "updated-product":
            out_path = write_updated_product_excel(
                src_p, tmp_path / "Updated_Product_Details.xlsx", effective.results, record.config
            )
            filename = "Updated_Product_Details.xlsx"
        else:
            out_path = write_reconciliation_report(
                tmp_path / "Reconciliation_Report.xlsx", effective, record.config
            )
            filename = "Reconciliation_Report.xlsx"
        data = out_path.read_bytes()

    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
