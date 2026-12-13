import type { CatalogProduct, InventoryFilters, StockTier } from "@/types/catalog";

export const DEFAULT_FILTERS: InventoryFilters = {
  search: "",
  categories: [],
  subCategories: [],
  includeArchived: false,
  brands: [],
  productTypes: [],
  units: [],
  stockTiers: [],
  minPrice: null,
  maxPrice: null,
  preset: "All Active",
};

export function getStockTier(stock: number): StockTier {
  if (stock <= 0) return "out";
  if (stock <= 5) return "low";
  if (stock >= 100_000) return "unlimited";
  return "healthy";
}

export function formatStock(stock: number): string {
  return stock >= 100_000
    ? `Unlimited (${(stock / 1_000_000).toFixed(2)}M+)`
    : stock.toLocaleString("en-IN");
}

export function discountPercent(product: CatalogProduct): number {
  return product.mrp_price > 0
    ? Math.max(0, Math.round((1 - product.price / product.mrp_price) * 100))
    : 0;
}

export function isArchivedProduct(product: CatalogProduct): boolean {
  return product.status === "Not Used" || product.category === "Not Used";
}

export function filterCatalog(
  products: CatalogProduct[],
  filters: InventoryFilters,
): CatalogProduct[] {
  const query = filters.search.trim().toLocaleLowerCase();
  return products.filter((product) => {
    if (!filters.includeArchived && isArchivedProduct(product)) return false;
    if (filters.categories.length && !filters.categories.includes(product.category)) return false;
    if (filters.subCategories.length && !filters.subCategories.includes(product.sub_category))
      return false;
    if (filters.brands.length && !filters.brands.includes(product.brand)) return false;
    if (filters.productTypes.length && !filters.productTypes.includes(product.product_type))
      return false;
    if (filters.units.length && !filters.units.includes(product.unit)) return false;
    if (filters.stockTiers.length && !filters.stockTiers.includes(getStockTier(product.stock)))
      return false;
    if (filters.minPrice !== null && product.price < filters.minPrice) return false;
    if (filters.maxPrice !== null && product.price > filters.maxPrice) return false;
    if (query) {
      const searchable = [
        product.parent_product_name,
        product.child_product_name,
        product.item_code,
        product.product_id,
        product.hindi_alias,
        product.english_alias,
      ]
        .join(" ")
        .toLocaleLowerCase();
      if (!searchable.includes(query)) return false;
    }
    switch (filters.preset) {
      case "Out of Stock":
        return product.stock === 0;
      case "Low Stock":
        return product.stock > 0 && product.stock <= 5;
      case "Discounted":
        return product.price < product.mrp_price;
      case "Price > MRP Anomaly":
        return product.price > product.mrp_price;
      case "Not Used + Sudh Desi Brand":
        return isArchivedProduct(product) && product.brand === "Sudh Desi";
      default:
        return true;
    }
  });
}

export function applyCatalogPatches(
  products: CatalogProduct[],
  patches: Partial<CatalogProduct>[],
): CatalogProduct[] {
  const patchByKey = new Map(
    patches.map((patch) => [
      patch.row_idx !== undefined ? `row:${patch.row_idx}` : `id:${patch.product_id}`,
      patch,
    ]),
  );
  return products.map((product) => {
    const patch =
      (product.row_idx !== undefined ? patchByKey.get(`row:${product.row_idx}`) : undefined) ??
      patchByKey.get(`id:${product.product_id}`);
    return patch ? { ...product, ...patch } : product;
  });
}

export function getCatalogFacets(products: CatalogProduct[]) {
  const unique = (values: string[]) =>
    [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b));
  return {
    categories: unique(products.map((product) => product.category)),
    subCategories: unique(products.map((product) => product.sub_category)),
    brands: unique(products.map((product) => product.brand)),
    units: unique(products.map((product) => product.unit)),
  };
}
