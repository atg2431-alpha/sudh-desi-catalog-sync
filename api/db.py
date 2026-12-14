"""Optional PostgreSQL persistence layer for Sudh Desi Operations Hub API."""

from __future__ import annotations

from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Optional

from src.models import (
    CandidateScore,
    CatalogItem,
    DataIssue,
    FarmerItem,
    MatchResult,
    SyncSummary,
)


def _clean_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    num = float(value)
    return num if math.isfinite(num) else None


def _normalize_db_url(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned or None


def serialize_issue(issue: DataIssue) -> dict[str, Any]:
    return {
        "source_file": issue.source_file,
        "row_idx": issue.row_idx,
        "severity": issue.severity,
        "issue_type": issue.issue_type,
        "details": issue.details,
    }


def deserialize_issue(raw: dict[str, Any]) -> DataIssue:
    return DataIssue(
        source_file=str(raw.get("source_file", "")),
        row_idx=raw.get("row_idx"),
        severity=raw.get("severity", "INFO"),
        issue_type=str(raw.get("issue_type", "")),
        details=str(raw.get("details", "")),
    )


def serialize_farmer_item(item: FarmerItem) -> dict[str, Any]:
    return {
        "row_indices": list(item.row_indices),
        "product_name": item.product_name,
        "category": item.category,
        "ordered_qty": _clean_float(item.ordered_qty),
        "delivered_qty": _clean_float(item.delivered_qty),
        "unit": item.unit,
        "cost_price": _clean_float(item.cost_price),
        "pack_size": _clean_float(item.pack_size),
        "count_of_pack": _clean_float(item.count_of_pack),
        "sale_price": _clean_float(item.sale_price),
        "mrp": _clean_float(item.mrp),
        "clean_name": item.clean_name,
        "aliases": list(item.aliases),
        "core_tokens": list(item.core_tokens),
        "canonical_qty": _clean_float(item.canonical_qty),
        "canonical_unit": item.canonical_unit,
        "stock_increment": _clean_float(item.stock_increment),
        "price_conflict": bool(item.price_conflict),
    }


def deserialize_farmer_item(raw: dict[str, Any]) -> FarmerItem:
    return FarmerItem(
        row_indices=[int(x) for x in raw.get("row_indices", [])],
        product_name=str(raw.get("product_name", "")),
        category=str(raw.get("category", "")),
        ordered_qty=_clean_float(raw.get("ordered_qty")),
        delivered_qty=_clean_float(raw.get("delivered_qty")),
        unit=str(raw.get("unit", "")),
        cost_price=_clean_float(raw.get("cost_price")),
        pack_size=_clean_float(raw.get("pack_size")),
        count_of_pack=_clean_float(raw.get("count_of_pack")),
        sale_price=_clean_float(raw.get("sale_price")),
        mrp=_clean_float(raw.get("mrp")),
        clean_name=str(raw.get("clean_name", "")),
        aliases=tuple(str(x) for x in raw.get("aliases", [])),
        core_tokens=tuple(str(x) for x in raw.get("core_tokens", [])),
        canonical_qty=_clean_float(raw.get("canonical_qty")),
        canonical_unit=str(raw.get("canonical_unit", "")),
        stock_increment=_clean_float(raw.get("stock_increment")),
        price_conflict=bool(raw.get("price_conflict", False)),
    )


def serialize_sync_payload(summary: SyncSummary) -> dict[str, Any]:
    """Serialize SyncSummary fields (excluding full catalog_items, reloaded from workbook bytes)."""
    farmer_items = [serialize_farmer_item(f) for f in summary.farmer_items]
    results = []
    for res in summary.results:
        results.append(
            {
                "farmer_item": serialize_farmer_item(res.farmer_item),
                "decision": res.decision,
                "matched_row_idx": res.matched_item.row_idx if res.matched_item else None,
                "confidence": _clean_float(res.confidence) or 0.0,
                "reason": res.reason,
                "match_method": res.match_method,
                "new_price": _clean_float(res.new_price),
                "new_mrp": _clean_float(res.new_mrp),
                "stock_delta": _clean_float(res.stock_delta),
                "new_stock": _clean_float(res.new_stock),
                "warnings": list(res.warnings),
                "candidates": [
                    {
                        "row_idx": c.catalog_item.row_idx,
                        "final_score": _clean_float(c.final_score) or 0.0,
                        "lexical_score": _clean_float(c.lexical_score) or 0.0,
                        "semantic_score": _clean_float(c.semantic_score) or 0.0,
                        "tfidf_score": _clean_float(c.tfidf_score) or 0.0,
                        "pack_compatibility": c.pack_compatibility,
                        "category_compatible": bool(c.category_compatible),
                        "is_active_category": bool(c.is_active_category),
                        "is_enabled": bool(c.is_enabled),
                        "notes": list(c.notes),
                    }
                    for c in res.candidates
                ],
            }
        )

    return {
        "farmer_items": farmer_items,
        "results": results,
        "issues": [serialize_issue(i) for i in summary.issues],
        "detected_formats": dict(summary.detected_formats),
    }


def deserialize_sync_payload(
    payload: dict[str, Any], catalog_items: list[CatalogItem]
) -> SyncSummary:
    """Reconstruct SyncSummary using re-parsed CatalogItem objects keyed by row_idx."""
    by_row = {item.row_idx: item for item in catalog_items}
    farmer_items = [deserialize_farmer_item(f) for f in payload.get("farmer_items", [])]
    farmer_by_name = {f.product_name: f for f in farmer_items}

    results: list[MatchResult] = []
    for raw_res in payload.get("results", []):
        raw_f = raw_res.get("farmer_item", {})
        fname = str(raw_f.get("product_name", ""))
        farmer = farmer_by_name.get(fname) or deserialize_farmer_item(raw_f)

        candidates: list[CandidateScore] = []
        for raw_c in raw_res.get("candidates", []):
            cat_item = by_row.get(int(raw_c["row_idx"]))
            if cat_item is None:
                continue
            candidates.append(
                CandidateScore(
                    catalog_item=cat_item,
                    final_score=float(raw_c.get("final_score", 0.0)),
                    lexical_score=float(raw_c.get("lexical_score", 0.0)),
                    semantic_score=float(raw_c.get("semantic_score", 0.0)),
                    tfidf_score=float(raw_c.get("tfidf_score", 0.0)),
                    pack_compatibility=str(raw_c.get("pack_compatibility", "unknown")),
                    category_compatible=bool(raw_c.get("category_compatible", True)),
                    is_active_category=bool(raw_c.get("is_active_category", True)),
                    is_enabled=bool(raw_c.get("is_enabled", True)),
                    notes=[str(n) for n in raw_c.get("notes", [])],
                )
            )

        matched_row = raw_res.get("matched_row_idx")
        matched_item = by_row.get(int(matched_row)) if matched_row is not None else None
        results.append(
            MatchResult(
                farmer_item=farmer,
                decision=raw_res.get("decision", "UNMATCHED"),
                matched_item=matched_item,
                confidence=float(raw_res.get("confidence", 0.0)),
                reason=str(raw_res.get("reason", "")),
                match_method=str(raw_res.get("match_method", "hybrid_rules")),
                candidates=candidates,
                new_price=_clean_float(raw_res.get("new_price")),
                new_mrp=_clean_float(raw_res.get("new_mrp")),
                stock_delta=_clean_float(raw_res.get("stock_delta")),
                new_stock=_clean_float(raw_res.get("new_stock")),
                warnings=[str(w) for w in raw_res.get("warnings", [])],
            )
        )

    issues = [deserialize_issue(i) for i in payload.get("issues", [])]
    return SyncSummary(
        catalog_items=catalog_items,
        farmer_items=farmer_items,
        results=results,
        issues=issues,
        detected_formats={str(k): str(v) for k, v in payload.get("detected_formats", {}).items()},
    )


class PostgresStore:
    """
    Lightweight PostgreSQL persistence using short-lived connections.

    Short-lived connections avoid keeping idle TCP sockets alive so serverless
    deployments (such as Railway Free tier app sleeping) can scale to zero.
    """

    def __init__(self, database_url: Optional[str] = None) -> None:
        self._url = _normalize_db_url(
            database_url if database_url is not None else os.getenv("DATABASE_URL")
        )
        self._schema_ready = False

    @property
    def enabled(self) -> bool:
        return bool(self._url)

    def _connect(self) -> Any:
        if not self._url:
            raise RuntimeError("DATABASE_URL is not configured.")
        import psycopg

        return psycopg.connect(self._url, connect_timeout=10)

    def ensure_schema(self) -> None:
        if not self.enabled or self._schema_ready:
            return
        ddl = """
        CREATE TABLE IF NOT EXISTS catalog_workspaces (
            id INTEGER PRIMARY KEY,
            filename TEXT NOT NULL,
            workbook_bytes BYTEA NOT NULL,
            issues_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS catalog_items (
            workspace_id INTEGER NOT NULL REFERENCES catalog_workspaces(id) ON DELETE CASCADE,
            row_idx INTEGER NOT NULL,
            product_id TEXT NOT NULL,
            item_code TEXT NOT NULL DEFAULT '',
            parent_name TEXT NOT NULL,
            child_name TEXT NOT NULL DEFAULT '',
            price DOUBLE PRECISION,
            mrp_price DOUBLE PRECISION,
            stock DOUBLE PRECISION,
            quantity DOUBLE PRECISION,
            unit TEXT NOT NULL DEFAULT '',
            product_type TEXT NOT NULL DEFAULT 'child_product',
            category TEXT NOT NULL DEFAULT '',
            subcategory TEXT NOT NULL DEFAULT '',
            brand TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Enabled',
            clean_name TEXT NOT NULL DEFAULT '',
            aliases_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            core_tokens_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            canonical_qty DOUBLE PRECISION,
            canonical_unit TEXT NOT NULL DEFAULT '',
            child_alt_qty DOUBLE PRECISION,
            child_alt_unit TEXT NOT NULL DEFAULT '',
            size_source TEXT NOT NULL DEFAULT '',
            pending_numeric_edits JSONB NOT NULL DEFAULT '{}'::jsonb,
            pending_status_edit TEXT,
            PRIMARY KEY (workspace_id, row_idx)
        );

        CREATE INDEX IF NOT EXISTS idx_catalog_items_ws_cat
            ON catalog_items (workspace_id, category);
        CREATE INDEX IF NOT EXISTS idx_catalog_items_ws_status
            ON catalog_items (workspace_id, status);

        CREATE TABLE IF NOT EXISTS sync_runs (
            run_id TEXT PRIMARY KEY,
            product_filename TEXT NOT NULL,
            product_bytes BYTEA NOT NULL,
            config_json JSONB NOT NULL,
            payload_json JSONB NOT NULL,
            manual_selections_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            applied_to_inventory BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()
        self._schema_ready = True

    def load_workspace(self, workspace_id: int = 1) -> Optional[dict[str, Any]]:
        if not self.enabled:
            return None
        self.ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT filename, workbook_bytes, issues_json
                    FROM catalog_workspaces
                    WHERE id = %s
                    """,
                    (workspace_id,),
                )
                ws_row = cur.fetchone()
                if not ws_row:
                    return None

                cur.execute(
                    """
                    SELECT row_idx, product_id, item_code, parent_name, child_name,
                           price, mrp_price, stock, quantity, unit, product_type,
                           category, subcategory, brand, status, clean_name,
                           aliases_json, core_tokens_json, canonical_qty, canonical_unit,
                           child_alt_qty, child_alt_unit, size_source,
                           pending_numeric_edits, pending_status_edit
                    FROM catalog_items
                    WHERE workspace_id = %s
                    ORDER BY row_idx ASC
                    """,
                    (workspace_id,),
                )
                rows = cur.fetchall()

        items: list[CatalogItem] = []
        pending_numeric: dict[int, dict[str, Optional[float]]] = {}
        pending_status: dict[int, str] = {}

        for r in rows:
            row_idx = int(r[0])
            items.append(
                CatalogItem(
                    row_idx=row_idx,
                    product_id=str(r[1]),
                    item_code=str(r[2] or ""),
                    parent_name=str(r[3] or ""),
                    child_name=str(r[4] or ""),
                    price=_clean_float(r[5]),
                    mrp_price=_clean_float(r[6]),
                    stock=_clean_float(r[7]),
                    quantity=_clean_float(r[8]),
                    unit=str(r[9] or ""),
                    product_type=str(r[10] or "child_product"),
                    category=str(r[11] or ""),
                    subcategory=str(r[12] or ""),
                    brand=str(r[13] or ""),
                    status=str(r[14] or "Enabled"),
                    clean_name=str(r[15] or ""),
                    aliases=tuple(str(x) for x in (r[16] or [])),
                    core_tokens=tuple(str(x) for x in (r[17] or [])),
                    canonical_qty=_clean_float(r[18]),
                    canonical_unit=str(r[19] or ""),
                    child_alt_qty=_clean_float(r[20]),
                    child_alt_unit=str(r[21] or ""),
                    size_source=str(r[22] or ""),
                )
            )
            num_edit = r[23] or {}
            if num_edit:
                pending_numeric[row_idx] = {
                    str(k): _clean_float(v) for k, v in num_edit.items()
                }
            if r[24] is not None:
                pending_status[row_idx] = str(r[24])

        issues = [deserialize_issue(i) for i in (ws_row[2] or [])]
        return {
            "filename": str(ws_row[0]),
            "workbook_bytes": bytes(ws_row[1]),
            "issues": issues,
            "items": items,
            "pending_numeric_edits": pending_numeric,
            "pending_status_edits": pending_status,
        }

    def save_workspace(
        self,
        filename: str,
        workbook_bytes: bytes,
        items: list[CatalogItem],
        issues: list[DataIssue],
        workspace_id: int = 1,
    ) -> None:
        if not self.enabled:
            return
        self.ensure_schema()
        issues_payload = json.dumps([serialize_issue(i) for i in issues])
        item_rows = [
            (
                workspace_id,
                it.row_idx,
                it.product_id,
                it.item_code,
                it.parent_name,
                it.child_name,
                _clean_float(it.price),
                _clean_float(it.mrp_price),
                _clean_float(it.stock),
                _clean_float(it.quantity),
                it.unit,
                it.product_type,
                it.category,
                it.subcategory,
                it.brand,
                it.status,
                it.clean_name,
                json.dumps(list(it.aliases)),
                json.dumps(list(it.core_tokens)),
                _clean_float(it.canonical_qty),
                it.canonical_unit,
                _clean_float(it.child_alt_qty),
                it.child_alt_unit,
                it.size_source,
                "{}",
                None,
            )
            for it in items
        ]

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO catalog_workspaces (id, filename, workbook_bytes, issues_json, updated_at)
                    VALUES (%s, %s, %s, %s::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        filename = EXCLUDED.filename,
                        workbook_bytes = EXCLUDED.workbook_bytes,
                        issues_json = EXCLUDED.issues_json,
                        updated_at = NOW()
                    """,
                    (workspace_id, filename, workbook_bytes, issues_payload),
                )
                cur.execute("DELETE FROM catalog_items WHERE workspace_id = %s", (workspace_id,))
                if item_rows:
                    cur.executemany(
                        """
                        INSERT INTO catalog_items (
                            workspace_id, row_idx, product_id, item_code, parent_name, child_name,
                            price, mrp_price, stock, quantity, unit, product_type,
                            category, subcategory, brand, status, clean_name,
                            aliases_json, core_tokens_json, canonical_qty, canonical_unit,
                            child_alt_qty, child_alt_unit, size_source,
                            pending_numeric_edits, pending_status_edit
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s::jsonb, %s::jsonb, %s, %s,
                            %s, %s, %s,
                            %s::jsonb, %s
                        )
                        """,
                        item_rows,
                    )
            conn.commit()

    def update_catalog_rows(
        self,
        items: list[CatalogItem],
        pending_numeric_edits: dict[int, dict[str, Optional[float]]],
        pending_status_edits: dict[int, str],
        workspace_id: int = 1,
    ) -> None:
        if not self.enabled or not items:
            return
        self.ensure_schema()
        params = [
            (
                _clean_float(it.price),
                _clean_float(it.mrp_price),
                _clean_float(it.stock),
                it.status,
                json.dumps(pending_numeric_edits.get(it.row_idx, {})),
                pending_status_edits.get(it.row_idx),
                workspace_id,
                it.row_idx,
            )
            for it in items
        ]
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    UPDATE catalog_items
                    SET price = %s,
                        mrp_price = %s,
                        stock = %s,
                        status = %s,
                        pending_numeric_edits = %s::jsonb,
                        pending_status_edit = %s
                    WHERE workspace_id = %s AND row_idx = %s
                    """,
                    params,
                )
                cur.execute(
                    "UPDATE catalog_workspaces SET updated_at = NOW() WHERE id = %s",
                    (workspace_id,),
                )
            conn.commit()

    def save_sync_run(
        self,
        run_id: str,
        product_filename: str,
        product_bytes: bytes,
        config: dict[str, Any],
        base_summary: SyncSummary,
        manual_selections: dict[str, Optional[CatalogItem]],
        applied_to_inventory: bool,
    ) -> None:
        if not self.enabled:
            return
        self.ensure_schema()
        payload_json = json.dumps(serialize_sync_payload(base_summary))
        manual_json = json.dumps(
            {
                fname: (chosen.row_idx if chosen is not None else None)
                for fname, chosen in manual_selections.items()
            }
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sync_runs (
                        run_id, product_filename, product_bytes, config_json,
                        payload_json, manual_selections_json, applied_to_inventory
                    ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                    ON CONFLICT (run_id) DO UPDATE SET
                        manual_selections_json = EXCLUDED.manual_selections_json,
                        applied_to_inventory = EXCLUDED.applied_to_inventory
                    """,
                    (
                        run_id,
                        product_filename,
                        product_bytes,
                        json.dumps(config),
                        payload_json,
                        manual_json,
                        bool(applied_to_inventory),
                    ),
                )
            conn.commit()

    def update_sync_run_state(
        self,
        run_id: str,
        manual_selections: dict[str, Optional[CatalogItem]],
        applied_to_inventory: bool,
    ) -> None:
        if not self.enabled:
            return
        self.ensure_schema()
        manual_json = json.dumps(
            {
                fname: (chosen.row_idx if chosen is not None else None)
                for fname, chosen in manual_selections.items()
            }
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE sync_runs
                    SET manual_selections_json = %s::jsonb,
                        applied_to_inventory = %s
                    WHERE run_id = %s
                    """,
                    (manual_json, bool(applied_to_inventory), run_id),
                )
            conn.commit()

    def load_sync_run(
        self,
        run_id: str,
        load_catalog_fn: Callable[[Path, dict[str, Any], list[DataIssue]], tuple[list[CatalogItem], str]],
    ) -> Optional[dict[str, Any]]:
        if not self.enabled:
            return None
        self.ensure_schema()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT product_filename, product_bytes, config_json, payload_json,
                           manual_selections_json, applied_to_inventory
                    FROM sync_runs
                    WHERE run_id = %s
                    """,
                    (run_id,),
                )
                row = cur.fetchone()
        if not row:
            return None

        product_filename = str(row[0])
        product_bytes = bytes(row[1])
        config = dict(row[2] or {})
        payload = dict(row[3] or {})
        manual_raw = dict(row[4] or {})
        applied = bool(row[5])

        with tempfile.TemporaryDirectory() as tmpdir:
            p_path = Path(tmpdir) / product_filename
            p_path.write_bytes(product_bytes)
            tmp_issues: list[DataIssue] = []
            catalog_items, _ = load_catalog_fn(p_path, config, tmp_issues)

        summary = deserialize_sync_payload(payload, catalog_items)
        by_row = {it.row_idx: it for it in catalog_items}
        manual_selections: dict[str, Optional[CatalogItem]] = {}
        for fname, row_val in manual_raw.items():
            manual_selections[str(fname)] = by_row.get(int(row_val)) if row_val is not None else None

        return {
            "run_id": run_id,
            "product_filename": product_filename,
            "product_bytes": product_bytes,
            "config": config,
            "base_summary": summary,
            "manual_selections": manual_selections,
            "applied_to_inventory": applied,
        }
