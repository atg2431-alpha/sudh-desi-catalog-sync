"""API integration tests for the FastAPI Inventory Explorer and Farmer Sync endpoints."""

from __future__ import annotations

import io
import openpyxl
from fastapi.testclient import TestClient

from api.db import deserialize_sync_payload, serialize_sync_payload
from api.server import _embeddings_available_by_config, app, state


client = TestClient(app)


def test_inventory_facets_query_presets_and_read_only_guard():
    state.load_default_catalog()

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["catalog_rows"] == 814

    # Default All Active excludes Not Used (374 rows -> 440 active)
    active_res = client.post("/api/inventory/query", json={"preset": "All Active"})
    assert active_res.status_code == 200
    assert active_res.json()["total"] == 440

    # Include archived returns all 814 rows
    all_res = client.post("/api/inventory/query", json={"includeArchived": True})
    assert all_res.status_code == 200
    assert all_res.json()["total"] == 814

    # Operational presets reflect real dataset counts
    not_used_sd = client.post(
        "/api/inventory/query",
        json={"preset": "Not Used + Sudh Desi Brand", "includeArchived": True},
    )
    assert not_used_sd.json()["total"] == 115

    anomalies = client.post(
        "/api/inventory/query",
        json={"preset": "Price > MRP Anomaly", "includeArchived": True},
    )
    assert anomalies.json()["total"] == 2

    # Read-Only mode rejects mutations with HTTP 403
    ro_resp = client.patch(
        "/api/inventory/mutate",
        json={"items": [{"row_idx": 89, "product_id": "5", "stock": 1000}], "edit_mode": False},
    )
    assert ro_resp.status_code == 403

    # Edit Mode permits mutation and preserves untouched columns in master xlsx export
    ed_resp = client.patch(
        "/api/inventory/mutate",
        headers={"X-Edit-Mode": "true"},
        json={"items": [{"row_idx": 89, "product_id": "5", "stock": 1005}], "edit_mode": True},
    )
    assert ed_resp.status_code == 200
    assert ed_resp.json()["updated"] == 1

    exp_resp = client.post("/api/inventory/export", json={"format": "xlsx", "scope": "master"})
    assert exp_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(exp_resp.content))
    assert wb["Products"].cell(89, 7).value == 1005
    assert wb["Products"].cell(89, 2).value == "Palak / Spinach - Natural"

    # Reset catalog back to clean baseline
    reset_resp = client.post("/api/inventory/load?reset=true")
    assert reset_resp.status_code == 200
    assert len(reset_resp.json()["products"]) == 814


def test_sync_run_resolve_apply_and_download():
    state.load_default_catalog()

    sync_resp = client.post(
        "/api/sync/run",
        data={
            "stock_mode": "count_of_pack",
            "use_embeddings": "false",
            "use_llm": "false",
            "use_builtin": "true",
        },
    )
    assert sync_resp.status_code == 200
    payload = sync_resp.json()
    run_id = payload["runId"]
    assert payload["catalogCount"] == 814
    assert payload["farmerCount"] == 9
    assert len(payload["updates"]) == 4

    # Resolve Rose Apple to Row 68, then revert cleanly
    res_resp = client.post(
        f"/api/sync/{run_id}/resolve",
        json={"farmer_product": "Rose Apple", "catalog_row": 68},
    )
    assert res_resp.status_code == 200
    assert len(res_resp.json()["result"]["updates"]) == 5

    revert_resp = client.post(
        f"/api/sync/{run_id}/resolve",
        json={"farmer_product": "Rose Apple", "catalog_row": None},
    )
    assert revert_resp.status_code == 200
    assert len(revert_resp.json()["result"]["updates"]) == 4

    # Applying sync to active catalog requires edit mode
    assert client.post(f"/api/sync/{run_id}/apply", json={"edit_mode": False}).status_code == 403
    apply_ok = client.post(f"/api/sync/{run_id}/apply", json={"edit_mode": True})
    assert apply_ok.status_code == 200
    assert apply_ok.json()["applied"] == 4

    # Download both deliverables
    dl_prod = client.get(f"/api/sync/{run_id}/download/updated-product")
    assert dl_prod.status_code == 200
    wb_prod = openpyxl.load_workbook(io.BytesIO(dl_prod.content))
    assert wb_prod["Products"].cell(89, 7).value == 1035

    dl_rep = client.get(f"/api/sync/{run_id}/download/reconciliation-report")
    assert dl_rep.status_code == 200
    wb_rep = openpyxl.load_workbook(io.BytesIO(dl_rep.content))
    assert "Summary" in wb_rep.sheetnames


def test_sync_payload_round_trip_and_embeddings_env_override(monkeypatch):
    state.load_default_catalog()
    sync_resp = client.post(
        "/api/sync/run",
        data={
            "stock_mode": "count_of_pack",
            "use_embeddings": "false",
            "use_llm": "false",
            "use_builtin": "true",
        },
    )
    assert sync_resp.status_code == 200
    run_id = sync_resp.json()["runId"]
    rec = state.sync_runs[run_id]

    payload = serialize_sync_payload(rec.base_summary)
    rehydrated = deserialize_sync_payload(payload, rec.base_summary.catalog_items)
    assert len(rehydrated.farmer_items) == len(rec.base_summary.farmer_items)
    assert [r.decision for r in rehydrated.results] == [
        r.decision for r in rec.base_summary.results
    ]
    assert [
        r.matched_item.row_idx if r.matched_item else None for r in rehydrated.results
    ] == [
        r.matched_item.row_idx if r.matched_item else None for r in rec.base_summary.results
    ]

    monkeypatch.setenv("USE_EMBEDDINGS", "false")
    assert _embeddings_available_by_config({"matching": {"use_embeddings": True}}) is False
