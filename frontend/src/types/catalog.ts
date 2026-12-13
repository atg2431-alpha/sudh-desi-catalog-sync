export type ProductStatus = "Enabled" | "Active" | "Draft" | "Not Used";
export type ProductType = "child_product" | "simple_product";
export type StockTier = "out" | "low" | "healthy" | "unlimited";

/** Catalog fields modeled after the Product Details Excel columns and backend loader. */
export interface CatalogProduct {
  row_idx?: number;
  product_id: string;
  item_code: string;
  parent_product_name: string;
  child_product_name: string;
  hindi_alias: string;
  english_alias: string;
  category: string;
  sub_category: string;
  quantity: number;
  unit: string;
  normalized_size?: string;
  price: number;
  mrp_price: number;
  stock: number;
  status: ProductStatus;
  product_type: ProductType;
  brand: string;
}

export interface InventoryFilters {
  search: string;
  categories: string[];
  subCategories: string[];
  includeArchived: boolean;
  brands: string[];
  productTypes: ProductType[];
  units: string[];
  stockTiers: StockTier[];
  minPrice: number | null;
  maxPrice: number | null;
  preset: string;
}

export type CatalogPatch = {
  row_idx?: number;
  product_id: string;
  price?: number;
  mrp_price?: number;
  stock?: number;
  status?: ProductStatus;
};

export interface SyncUpdate {
  id: string;
  farmerProduct: string;
  catalogRow: number;
  catalogSku: string;
  catalogName?: string;
  oldPrice: number;
  newPrice: number;
  oldMrp: number;
  newMrp: number;
  oldStock: number;
  stockDelta: number;
  newStock: number;
  confidence: number;
  explanation: string;
}

export interface SyncReview {
  id: string;
  farmerProduct: string;
  quantity: string;
  salePrice: number;
  mrp: number;
  reason?: string;
  candidates: { label: string; row: number | null; product_id?: string | null }[];
  resolved: string | null;
  resolvedRow?: number | null;
}

export interface SyncUnmatched {
  product: string;
  category?: string;
  delivered?: string;
  packSize?: string;
  saleMrp?: string;
  closestCandidate: string;
  score: number;
  reason: string;
}

export interface DataQualityIssue {
  severity: "INFO" | "WARNING" | "ERROR";
  file: string;
  row: number | null;
  issue: string;
  details: string;
}

export interface SyncRunResult {
  runId: string;
  catalogCount: number;
  farmerCount: number;
  updates: SyncUpdate[];
  reviews: SyncReview[];
  unmatched: SyncUnmatched[];
  issues: DataQualityIssue[];
  appliedToInventory?: boolean;
}
