import { MOCK_CATALOG, MOCK_SYNC_RESULT } from "@/data/mockCatalog";
import { filterCatalog } from "@/lib/catalog-utils";
import { catalogCsvBlob, catalogWorkbookBlob } from "@/lib/workbook";
import type {
  CatalogPatch,
  CatalogProduct,
  InventoryFilters,
  SyncRunResult,
} from "@/types/catalog";

export const DEFAULT_API_BASE_URL = import.meta.env["VITE_API_BASE_URL"] || "http://localhost:8000";

function endpoint(baseUrl: string, path: string) {
  return `${baseUrl.replace(/\/$/, "")}${path}`;
}

export interface BackendHealth {
  status: string;
  catalog_rows?: number;
  catalog_filename?: string;
  database_connected?: boolean;
  embeddings_enabled?: boolean;
  llm_configured?: {
    gemini?: boolean;
    openai?: boolean;
  };
}

async function requestJson<T>(
  baseUrl: string,
  path: string,
  init?: RequestInit,
  retries = 1,
): Promise<T> {
  let lastError: unknown;
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      const response = await fetch(endpoint(baseUrl, path), init);
      if (response.ok) {
        return response.json() as Promise<T>;
      }
      if (attempt < retries && [502, 503, 504].includes(response.status)) {
        await new Promise((resolve) => setTimeout(resolve, 2500));
        continue;
      }
      const detail = await response.text().catch(() => "");
      throw new Error(detail || `Backend request failed (${response.status})`);
    } catch (err) {
      lastError = err;
      if (
        attempt < retries &&
        !(err instanceof Error && err.message.startsWith("Backend request failed"))
      ) {
        await new Promise((resolve) => setTimeout(resolve, 2500));
        continue;
      }
      throw err;
    }
  }
  throw lastError instanceof Error ? lastError : new Error("Backend request failed");
}

export async function fetchBackendHealth(baseUrl: string): Promise<BackendHealth | null> {
  try {
    return await requestJson<BackendHealth>(baseUrl, "/api/health", { method: "GET" }, 2);
  } catch {
    return null;
  }
}

export async function checkBackendHealth(baseUrl: string): Promise<boolean> {
  return (await fetchBackendHealth(baseUrl)) !== null;
}

export interface LoadedInventoryResponse {
  products: CatalogProduct[];
  filename: string;
  connected: boolean;
}

export async function loadInventory(
  baseUrl: string,
  options?: { file?: File; reset?: boolean },
): Promise<LoadedInventoryResponse> {
  try {
    let init: RequestInit;
    if (options?.file) {
      const form = new FormData();
      form.append("file", options.file);
      init = { method: "POST", body: form };
    } else {
      const query = options?.reset ? "?reset=true" : "";
      const data = await requestJson<{ products: CatalogProduct[]; filename?: string }>(
        baseUrl,
        `/api/inventory/load${query}`,
        { method: "POST" },
        2,
      );
      return {
        products: data.products,
        filename: data.filename ?? "Product Details XL.xls",
        connected: true,
      };
    }
    const data = await requestJson<{ products: CatalogProduct[]; filename?: string }>(
      baseUrl,
      "/api/inventory/load",
      init,
    );
    return {
      products: data.products,
      filename: data.filename ?? options.file.name,
      connected: true,
    };
  } catch {
    return {
      products: MOCK_CATALOG,
      filename: "Product Details XL.xls",
      connected: false,
    };
  }
}

export async function queryInventory(
  baseUrl: string,
  filters: InventoryFilters,
): Promise<{ products: CatalogProduct[]; connected: boolean }> {
  try {
    const data = await requestJson<CatalogProduct[] | { products: CatalogProduct[] }>(
      baseUrl,
      "/api/inventory/query",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filters),
      },
    );
    return { products: Array.isArray(data) ? data : data.products, connected: true };
  } catch {
    return { products: filterCatalog(MOCK_CATALOG, filters), connected: false };
  }
}

export async function mutateInventory(
  baseUrl: string,
  patches: CatalogPatch[],
  editMode: boolean,
): Promise<{ products?: CatalogProduct[]; connected: boolean }> {
  try {
    const data = await requestJson<{ products?: CatalogProduct[] }>(
      baseUrl,
      "/api/inventory/mutate",
      {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          "X-Edit-Mode": editMode ? "true" : "false",
        },
        body: JSON.stringify({ items: patches, edit_mode: editMode }),
      },
    );
    return data.products ? { products: data.products, connected: true } : { connected: true };
  } catch {
    return { connected: false };
  }
}

export async function exportInventory(
  baseUrl: string,
  products: CatalogProduct[],
  format: "csv" | "xlsx",
  scope: "filtered" | "master" = "filtered",
): Promise<{ blob: Blob; connected: boolean }> {
  try {
    const response = await fetch(endpoint(baseUrl, "/api/inventory/export"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        format,
        scope,
        row_indices:
          scope === "filtered" ? products.map((p) => p.row_idx).filter(Boolean) : undefined,
      }),
    });
    if (!response.ok) throw new Error("Export is unavailable");
    return { blob: await response.blob(), connected: true };
  } catch {
    return {
      blob: format === "csv" ? catalogCsvBlob(products) : catalogWorkbookBlob(products),
      connected: false,
    };
  }
}

export async function runCatalogSync(
  baseUrl: string,
  options: {
    stockRule: "count_of_pack" | "delivered_qty";
    localEmbeddings: boolean;
    escalateFlagged: boolean;
    builtInAssignments: boolean;
    farmerFile?: File;
    productFile?: File;
  },
): Promise<{ result: SyncRunResult; connected: boolean }> {
  try {
    const form = new FormData();
    form.append("stock_mode", options.stockRule);
    form.append("use_embeddings", String(options.localEmbeddings));
    form.append("use_llm", String(options.escalateFlagged));
    form.append("use_builtin", String(options.builtInAssignments));
    if (!options.builtInAssignments && options.farmerFile) {
      form.append("farmer_file", options.farmerFile);
    }
    if (!options.builtInAssignments && options.productFile) {
      form.append("product_file", options.productFile);
    }
    const result = await requestJson<SyncRunResult>(baseUrl, "/api/sync/run", {
      method: "POST",
      body: form,
    });
    return { result, connected: true };
  } catch {
    return { result: structuredClone(MOCK_SYNC_RESULT), connected: false };
  }
}

export async function resolveSyncItem(
  baseUrl: string,
  runId: string,
  farmerProduct: string,
  catalogRow: number | null,
): Promise<{ result?: SyncRunResult; connected: boolean }> {
  try {
    const data = await requestJson<{ result: SyncRunResult }>(
      baseUrl,
      `/api/sync/${encodeURIComponent(runId)}/resolve`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ farmer_product: farmerProduct, catalog_row: catalogRow }),
      },
    );
    return { result: data.result, connected: true };
  } catch {
    return { connected: false };
  }
}

export async function applySyncToInventory(
  baseUrl: string,
  runId: string,
  editMode: boolean,
): Promise<{ applied: number; connected: boolean }> {
  try {
    const data = await requestJson<{ applied: number }>(
      baseUrl,
      `/api/sync/${encodeURIComponent(runId)}/apply`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Edit-Mode": editMode ? "true" : "false",
        },
        body: JSON.stringify({ edit_mode: editMode }),
      },
    );
    return { applied: data.applied, connected: true };
  } catch {
    return { applied: 0, connected: false };
  }
}

export async function downloadSyncFile(
  baseUrl: string,
  runId: string,
  type: "updated-product" | "reconciliation-report",
  products: CatalogProduct[],
): Promise<{ blob: Blob; connected: boolean }> {
  try {
    const response = await fetch(
      endpoint(baseUrl, `/api/sync/${encodeURIComponent(runId)}/download/${type}`),
    );
    if (!response.ok) throw new Error("Sync export is unavailable");
    return { blob: await response.blob(), connected: true };
  } catch {
    const rows =
      type === "updated-product"
        ? products
        : MOCK_SYNC_RESULT.issues.map((issue) => ({ ...issue }));
    return { blob: catalogWorkbookBlob(rows as CatalogProduct[], type), connected: false };
  }
}
