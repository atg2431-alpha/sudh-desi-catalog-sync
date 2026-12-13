import { describe, expect, it } from "vitest";

import { MOCK_CATALOG } from "@/data/mockCatalog";
import {
  DEFAULT_FILTERS,
  filterCatalog,
  formatStock,
  getStockTier,
  isArchivedProduct,
} from "@/lib/catalog-utils";

describe("catalog operational rules", () => {
  it("keeps archived rows out of All Active by default", () => {
    const rows = filterCatalog(MOCK_CATALOG, DEFAULT_FILTERS);
    expect(rows.some((product) => isArchivedProduct(product))).toBe(false);
    expect(rows.length).toBeLessThan(MOCK_CATALOG.length);
  });

  it("classifies stock thresholds and formats unlimited sentinels", () => {
    expect(getStockTier(0)).toBe("out");
    expect(getStockTier(5)).toBe("low");
    expect(getStockTier(6)).toBe("healthy");
    expect(getStockTier(100_000)).toBe("unlimited");
    expect(formatStock(9_997_553)).toBe("Unlimited (10.00M+)");
  });

  it("surfaces the sale price above MRP anomaly preset", () => {
    const rows = filterCatalog(MOCK_CATALOG, { ...DEFAULT_FILTERS, preset: "Price > MRP Anomaly" });
    expect(rows.map((product) => product.item_code)).toContain("SUDH-RFLR-500");
  });
});
