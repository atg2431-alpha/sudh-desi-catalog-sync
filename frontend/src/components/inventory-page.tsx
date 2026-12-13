import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FilterX,
  LockKeyhole,
  Pencil,
  Plus,
  Search,
  Upload,
  X,
} from "lucide-react";

import { useOperations } from "@/components/app-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  DEFAULT_FILTERS,
  discountPercent,
  filterCatalog,
  formatStock,
  getCatalogFacets,
  getStockTier,
} from "@/lib/catalog-utils";
import { exportInventory, loadInventory, mutateInventory } from "@/lib/api";
import { parseCatalogWorkbook } from "@/lib/workbook";
import { MOCK_CATALOG } from "@/data/mockCatalog";
import type {
  CatalogPatch,
  CatalogProduct,
  InventoryFilters,
  ProductStatus,
} from "@/types/catalog";
import { cn } from "@/lib/utils";

const presets = [
  "All Active",
  "Out of Stock",
  "Low Stock",
  "Discounted",
  "Price > MRP Anomaly",
  "Not Used + Sudh Desi Brand",
];
const tierOptions = [
  { value: "out", label: "Out of Stock" },
  { value: "low", label: "Low · 1–5" },
  { value: "healthy", label: "Healthy" },
  { value: "unlimited", label: "Unlimited sentinel" },
] as const;
const statusOptions: ProductStatus[] = ["Enabled", "Active", "Draft", "Not Used"];
const pageSize = 15;
type SortKey =
  | "parent_product_name"
  | "item_code"
  | "category"
  | "quantity"
  | "price"
  | "mrp_price"
  | "stock"
  | "status";

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function currency(value: number) {
  return `₹${value.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function stockBadge(stock: number) {
  const tier = getStockTier(stock);
  return (
    <Badge
      variant="outline"
      className={cn(
        "tabular-nums font-medium",
        tier === "out" && "border-destructive/20 bg-destructive/5 text-destructive",
        tier === "low" && "border-warning/30 bg-warning/10 text-warning-foreground",
        tier === "unlimited" && "border-primary/20 bg-primary/5 text-primary",
        tier === "healthy" && "border-border bg-muted/50 text-foreground",
      )}
    >
      {tier === "unlimited" ? <span className="mr-1.5 size-1.5 rounded-full bg-primary" /> : null}
      {formatStock(stock)}
    </Badge>
  );
}

function FieldSelect({
  label,
  options,
  value,
  onChange,
  multiple = false,
  disabled = false,
}: {
  label: string;
  options: string[];
  value: string | string[];
  onChange: (value: string | string[]) => void;
  multiple?: boolean;
  disabled?: boolean;
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
      <span>{label}</span>
      <select
        multiple={multiple}
        disabled={disabled}
        value={value}
        onChange={(event) =>
          onChange(
            multiple
              ? Array.from(event.currentTarget.selectedOptions, (option) => option.value)
              : event.currentTarget.value,
          )
        }
        className={cn(
          "h-9 min-w-0 rounded-lg border border-input bg-background px-2 text-xs font-medium normal-case tracking-normal text-foreground outline-hidden focus-visible:ring-2 focus-visible:ring-ring",
          multiple && "h-[76px] py-1",
          disabled && "opacity-50",
        )}
      >
        {!multiple && <option value="">All</option>}
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}

function FilterChip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <button
      type="button"
      onClick={onRemove}
      className="inline-flex items-center gap-1 rounded-full border border-border bg-card px-2.5 py-1 text-[10px] font-medium text-muted-foreground transition-colors hover:border-primary/30 hover:text-foreground"
    >
      {label}
      <X className="size-3" />
    </button>
  );
}

export function InventoryPage() {
  const { apiBaseUrl, connected, editMode, setEditMode } = useOperations();
  const [products, setProducts] = useState<CatalogProduct[]>(MOCK_CATALOG);
  const [workbookName, setWorkbookName] = useState("Product Details XL.xls");
  const [filters, setFilters] = useState<InventoryFilters>(DEFAULT_FILTERS);
  const [view, setView] = useState("table");
  const [sortKey, setSortKey] = useState<SortKey>("parent_product_name");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [dirtyIds, setDirtyIds] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [bulkPercent, setBulkPercent] = useState("5");
  const [bulkRestock, setBulkRestock] = useState("10");
  const [excludeSentinel, setExcludeSentinel] = useState(true);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    loadInventory(apiBaseUrl).then(({ products: loaded, filename }) => {
      if (active && loaded.length) {
        setProducts(loaded);
        setWorkbookName(filename);
      }
    });
    return () => {
      active = false;
    };
  }, [apiBaseUrl]);

  const facets = useMemo(() => getCatalogFacets(products), [products]);
  const filtered = useMemo(() => filterCatalog(products, filters), [products, filters]);
  const sorted = useMemo(
    () =>
      [...filtered].sort((a, b) => {
        const left = a[sortKey];
        const right = b[sortKey];
        const comparison =
          typeof left === "number" && typeof right === "number"
            ? left - right
            : String(left).localeCompare(String(right));
        return sortDirection === "asc" ? comparison : -comparison;
      }),
    [filtered, sortKey, sortDirection],
  );
  const pageCount = Math.max(1, Math.ceil(sorted.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const pageRows = sorted.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const rowKey = (p: CatalogProduct) =>
    p.row_idx !== undefined ? `${p.row_idx}:${p.product_id}` : p.product_id;
  const selectedProduct = products.find((product) => rowKey(product) === detailId) ?? null;

  const totalDiscount = filtered.reduce((total, product) => total + discountPercent(product), 0);
  const averagePrice = filtered.length
    ? filtered.reduce((total, product) => total + product.price, 0) / filtered.length
    : 0;
  const outOfStock = filtered.filter((product) => product.stock === 0).length;
  const averageDiscount = filtered.length ? totalDiscount / filtered.length : 0;

  const categoryData = Object.entries(
    filtered.reduce<Record<string, number>>((accumulator, product) => {
      accumulator[product.category] = (accumulator[product.category] ?? 0) + 1;
      return accumulator;
    }, {}),
  )
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 7);

  const visibleForStock = excludeSentinel
    ? filtered.filter((product) => product.stock < 100_000)
    : filtered;
  const stockData = [
    {
      name: "Out of stock",
      value: visibleForStock.filter((product) => product.stock === 0).length,
      color: "var(--destructive)",
    },
    {
      name: "Low 1–5",
      value: visibleForStock.filter((product) => product.stock > 0 && product.stock <= 5).length,
      color: "var(--warning)",
    },
    {
      name: "Healthy",
      value: visibleForStock.filter((product) => product.stock > 5 && product.stock < 100_000)
        .length,
      color: "var(--primary)",
    },
    ...(!excludeSentinel
      ? [
          {
            name: "Unlimited",
            value: visibleForStock.filter((product) => product.stock >= 100_000).length,
            color: "var(--chart-4)",
          },
        ]
      : []),
  ].filter((entry) => entry.value > 0);

  const activeChips = [
    ...(filters.search
      ? [
          {
            label: `Search: ${filters.search}`,
            clear: () => setFilters((current) => ({ ...current, search: "" })),
          },
        ]
      : []),
    ...filters.categories.map((value) => ({
      label: value,
      clear: () =>
        setFilters((current) => ({
          ...current,
          categories: current.categories.filter((entry) => entry !== value),
          subCategories: [],
        })),
    })),
    ...filters.subCategories.map((value) => ({
      label: value,
      clear: () =>
        setFilters((current) => ({
          ...current,
          subCategories: current.subCategories.filter((entry) => entry !== value),
        })),
    })),
    ...filters.brands.map((value) => ({
      label: value,
      clear: () =>
        setFilters((current) => ({
          ...current,
          brands: current.brands.filter((entry) => entry !== value),
        })),
    })),
    ...filters.productTypes.map((value) => ({
      label: value.replace("_", " "),
      clear: () =>
        setFilters((current) => ({
          ...current,
          productTypes: current.productTypes.filter((entry) => entry !== value),
        })),
    })),
    ...filters.units.map((value) => ({
      label: value,
      clear: () =>
        setFilters((current) => ({
          ...current,
          units: current.units.filter((entry) => entry !== value),
        })),
    })),
    ...filters.stockTiers.map((value) => ({
      label: tierOptions.find((tier) => tier.value === value)?.label ?? value,
      clear: () =>
        setFilters((current) => ({
          ...current,
          stockTiers: current.stockTiers.filter((entry) => entry !== value),
        })),
    })),
    ...(filters.includeArchived
      ? [
          {
            label: "Archived included",
            clear: () => setFilters((current) => ({ ...current, includeArchived: false })),
          },
        ]
      : []),
    ...(filters.minPrice !== null
      ? [
          {
            label: `Min ₹${filters.minPrice}`,
            clear: () => setFilters((current) => ({ ...current, minPrice: null })),
          },
        ]
      : []),
    ...(filters.maxPrice !== null
      ? [
          {
            label: `Max ₹${filters.maxPrice}`,
            clear: () => setFilters((current) => ({ ...current, maxPrice: null })),
          },
        ]
      : []),
    ...(filters.preset !== "All Active"
      ? [{ label: filters.preset, clear: () => setFilters(DEFAULT_FILTERS) }]
      : []),
  ];

  const updateProduct = (key: string, patch: Partial<CatalogProduct>) => {
    setProducts((current) =>
      current.map((product) => (rowKey(product) === key ? { ...product, ...patch } : product)),
    );
    setDirtyIds((current) => (current.includes(key) ? current : [...current, key]));
  };

  const choosePreset = (preset: string) => {
    setFilters((current) => ({
      ...current,
      preset,
      includeArchived:
        preset === "Not Used + Sudh Desi Brand" || preset === "Price > MRP Anomaly" ? true : false,
    }));
    setPage(1);
  };

  const toggleSort = (key: SortKey) => {
    setSortDirection((current) => (sortKey === key ? (current === "asc" ? "desc" : "asc") : "asc"));
    setSortKey(key);
  };

  const toggleSelected = (key: string) =>
    setSelectedIds((current) =>
      current.includes(key) ? current.filter((entry) => entry !== key) : [...current, key],
    );

  const patchSelected = (makePatch: (product: CatalogProduct) => Partial<CatalogProduct>) => {
    const chosen = new Set(selectedIds);
    setProducts((current) =>
      current.map((product) =>
        chosen.has(rowKey(product)) ? { ...product, ...makePatch(product) } : product,
      ),
    );
    setDirtyIds((current) => [...new Set([...current, ...selectedIds])]);
    setMessage(
      `${selectedIds.length} selected SKU${selectedIds.length === 1 ? "" : "s"} updated (click Save Changes to persist).`,
    );
  };

  const saveChanges = async () => {
    const dirty = new Set(dirtyIds);
    const patches: CatalogPatch[] = products
      .filter((product) => dirty.has(rowKey(product)))
      .map(({ row_idx, product_id, price, mrp_price, stock, status }) => ({
        ...(row_idx !== undefined ? { row_idx } : {}),
        product_id,
        price,
        mrp_price,
        stock,
        status,
      }));
    const { products: updatedProducts, connected: ok } = await mutateInventory(
      apiBaseUrl,
      patches,
      editMode,
    );
    if (updatedProducts?.length) {
      setProducts(updatedProducts);
    }
    setDirtyIds([]);
    setMessage(
      ok
        ? `${patches.length} catalog change${patches.length === 1 ? "" : "s"} saved to active backend catalog.`
        : `${patches.length} change${patches.length === 1 ? "" : "s"} active in demo session; connect FastAPI backend to persist.`,
    );
  };

  const exportRows = async (
    format: "csv" | "xlsx",
    rows: CatalogProduct[],
    filename: string,
    scope: "filtered" | "master",
  ) => {
    const { blob } = await exportInventory(apiBaseUrl, rows, format, scope);
    downloadBlob(blob, filename);
    setMessage(`${rows.length.toLocaleString("en-IN")} rows exported to ${filename}.`);
  };

  const importFile = async (file: File | undefined) => {
    if (!file) return;
    try {
      const res = await loadInventory(apiBaseUrl, { file });
      if (res.connected && res.products.length) {
        setProducts(res.products);
        setWorkbookName(res.filename);
        setFilters(DEFAULT_FILTERS);
        setPage(1);
        setDirtyIds([]);
        setMessage(
          `${res.products.length.toLocaleString("en-IN")} SKUs loaded from ${res.filename} via FastAPI backend.`,
        );
      } else {
        const imported = await parseCatalogWorkbook(file);
        if (!imported.length) throw new Error("No product rows found");
        setProducts(imported);
        setWorkbookName(file.name);
        setFilters(DEFAULT_FILTERS);
        setPage(1);
        setDirtyIds([]);
        setMessage(`${imported.length.toLocaleString("en-IN")} products loaded from ${file.name}.`);
      }
    } catch {
      setMessage(
        "That workbook could not be read. Please choose a valid .xls or .xlsx catalog file.",
      );
    }
    if (fileInput.current) fileInput.current.value = "";
  };

  const reset = async () => {
    const res = await loadInventory(apiBaseUrl, { reset: true });
    setProducts(res.products);
    setWorkbookName(res.filename);
    setFilters(DEFAULT_FILTERS);
    setPage(1);
    setSelectedIds([]);
    setDirtyIds([]);
    setMessage(
      res.connected
        ? "Default workspace Product Details catalog reloaded."
        : "Default sample catalog restored.",
    );
  };

  const header = (label: string, key: SortKey) => (
    <button
      type="button"
      onClick={() => toggleSort(key)}
      className="inline-flex items-center gap-1 whitespace-nowrap text-left text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground hover:text-foreground"
    >
      {label}
      {sortKey === key ? (
        sortDirection === "asc" ? (
          <ArrowUp className="size-3" />
        ) : (
          <ArrowDown className="size-3" />
        )
      ) : (
        <ArrowUpDown className="size-3 opacity-40" />
      )}
    </button>
  );

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-5 xl:flex-row xl:items-end">
        <div className="min-w-0">
          <div className="mb-2 flex items-center gap-2">
            <span className="rounded-full border border-primary/15 bg-primary/5 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-primary">
              Catalog operations
            </span>
            <span className="text-[11px] text-muted-foreground">
              {connected ? "Synced with Python backend" : "Demo workbook preview"}
            </span>
          </div>
          <h1 className="text-3xl font-semibold tracking-tight text-foreground">
            Inventory Explorer
          </h1>
          <p className="mt-1.5 max-w-2xl text-sm text-muted-foreground">
            Browse, filter, analyze, and safely update the Sudh Desi product catalog without
            wrestling raw spreadsheets.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-1 flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2">
            <FileSpreadsheet className="size-4 text-primary" />
            <div>
              <p className="text-[11px] font-semibold">{workbookName}</p>
              <p className="text-[9px] text-muted-foreground tabular-nums">
                {products.length.toLocaleString("en-IN")} SKUs
              </p>
            </div>
          </div>
          <input
            ref={fileInput}
            type="file"
            accept=".xls,.xlsx"
            className="sr-only"
            aria-label="Upload catalog workbook"
            onChange={(event) => void importFile(event.currentTarget.files?.[0])}
          />
          <Button variant="outline" size="sm" onClick={() => fileInput.current?.click()}>
            <Upload className="size-3.5" />
            Upload Catalog
          </Button>
          <Button variant="ghost" size="sm" onClick={() => void reset()}>
            Reset Default
          </Button>
        </div>
      </section>

      <div className="flex flex-col justify-between gap-3 rounded-2xl border border-border bg-card px-4 py-3.5 md:flex-row md:items-center">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center rounded-xl border border-border bg-muted/60 p-1">
            <button
              type="button"
              onClick={() => setEditMode(false)}
              className={cn(
                "flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition-colors",
                !editMode
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <LockKeyhole className="size-3.5" />
              Read-Only
            </button>
            <button
              type="button"
              onClick={() => setEditMode(true)}
              className={cn(
                "flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition-colors",
                editMode
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <Pencil className="size-3.5" />
              Edit Mode
            </button>
          </div>
          <Badge
            variant="outline"
            className={cn(
              "rounded-full px-2.5 py-1 text-[10px]",
              editMode
                ? "border-primary/20 bg-primary/5 text-primary"
                : "border-border bg-muted/40 text-muted-foreground",
            )}
          >
            {editMode ? "Editing Enabled" : "Viewing — Read-Only"}
          </Badge>
          <span className="hidden text-xs text-muted-foreground lg:inline">
            {editMode
              ? "Inline & bulk edits unlocked; click Save Changes to commit."
              : "Mutations are locked for read-only users."}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              void exportRows("csv", filtered, "sudh-desi-filtered-inventory.csv", "filtered")
            }
          >
            <Download className="size-3.5" />
            Export Filtered (.csv)
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              void exportRows("xlsx", products, "Updated_Product_Details.xlsx", "master")
            }
          >
            <Download className="size-3.5" />
            Download Master (.xlsx)
          </Button>
          {editMode && (
            <Button size="sm" disabled={!dirtyIds.length} onClick={() => void saveChanges()}>
              <Check className="size-3.5" />
              Save Changes{dirtyIds.length ? ` · ${dirtyIds.length}` : ""}
            </Button>
          )}
        </div>
      </div>

      <section
        aria-label="One-click operational presets"
        className="flex flex-wrap items-center gap-2"
      >
        <span className="mr-1 text-[10px] font-bold uppercase tracking-[0.12em] text-muted-foreground">
          Quick views
        </span>
        {presets.map((preset) => (
          <button
            key={preset}
            type="button"
            onClick={() => choosePreset(preset)}
            className={cn(
              "rounded-full border px-3 py-1.5 text-[11px] font-medium transition-all",
              filters.preset === preset
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border bg-card text-muted-foreground hover:border-primary/35 hover:text-foreground",
            )}
          >
            {preset}
          </button>
        ))}
      </section>

      <Card className="overflow-hidden rounded-2xl border-border/90 shadow-xs">
        <CardHeader className="flex flex-row items-center justify-between gap-3 border-b border-border/70 px-5 py-4">
          <div>
            <CardTitle className="text-sm font-semibold">Filter catalog</CardTitle>
            <p className="mt-1 text-[11px] text-muted-foreground">
              Combine search and facets to narrow the active workbook.
            </p>
          </div>
          <span className="rounded-lg bg-muted px-2.5 py-1.5 text-[11px] font-semibold tabular-nums text-foreground">
            {filtered.length.toLocaleString("en-IN")} results
          </span>
        </CardHeader>
        <CardContent className="space-y-4 p-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-6">
            <label className="relative flex flex-col gap-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground sm:col-span-2">
              <span>Search all product fields</span>
              <Search className="absolute bottom-2.5 left-3 size-3.5 text-muted-foreground" />
              <Input
                className="h-9 pl-9 text-xs normal-case tracking-normal"
                placeholder="Product, SKU, alias, Hindi or English…"
                value={filters.search}
                onChange={(event) => {
                  setFilters((current) => ({ ...current, search: event.target.value }));
                  setPage(1);
                }}
              />
            </label>
            <FieldSelect
              label="Category · multi-select"
              options={facets.categories}
              value={filters.categories}
              multiple
              onChange={(value) =>
                setFilters((current) => ({
                  ...current,
                  categories: value as string[],
                  subCategories: [],
                  includeArchived:
                    (value as string[]).includes("Not Used") || current.includeArchived,
                }))
              }
            />
            <FieldSelect
              label="Sub-category · multi-select"
              options={facets.subCategories.filter(
                (sub) =>
                  !filters.categories.length ||
                  products.some(
                    (product) =>
                      filters.categories.includes(product.category) && product.sub_category === sub,
                  ),
              )}
              value={filters.subCategories}
              multiple
              onChange={(value) =>
                setFilters((current) => ({ ...current, subCategories: value as string[] }))
              }
              disabled={!facets.subCategories.length}
            />
            <FieldSelect
              label="Brand"
              options={facets.brands}
              value={filters.brands[0] ?? ""}
              onChange={(value) =>
                setFilters((current) => ({ ...current, brands: value ? [value as string] : [] }))
              }
            />
            <FieldSelect
              label="Product Type"
              options={["child_product", "simple_product"]}
              value={filters.productTypes[0] ?? ""}
              onChange={(value) =>
                setFilters((current) => ({
                  ...current,
                  productTypes: value ? [value as "child_product" | "simple_product"] : [],
                }))
              }
            />
            <FieldSelect
              label="Unit"
              options={facets.units}
              value={filters.units[0] ?? ""}
              onChange={(value) =>
                setFilters((current) => ({ ...current, units: value ? [value as string] : [] }))
              }
            />
            <FieldSelect
              label="Stock Tier"
              options={tierOptions.map((option) => option.label)}
              value={filters.stockTiers.map(
                (tier) => tierOptions.find((option) => option.value === tier)?.label ?? tier,
              )}
              onChange={(value) =>
                setFilters((current) => ({
                  ...current,
                  stockTiers: (value as string[])
                    .map((label) => tierOptions.find((option) => option.label === label)?.value)
                    .filter((entry): entry is "out" | "low" | "healthy" | "unlimited" =>
                      Boolean(entry),
                    ),
                }))
              }
              multiple
            />
            <div className="flex flex-col gap-1.5">
              <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                Sale price · ₹
              </span>
              <div className="flex items-center gap-2">
                <Input
                  type="number"
                  min="0"
                  aria-label="Minimum sale price"
                  className="h-9 text-xs tabular-nums"
                  placeholder="Min"
                  value={filters.minPrice ?? ""}
                  onChange={(event) =>
                    setFilters((current) => ({
                      ...current,
                      minPrice: event.target.value === "" ? null : Number(event.target.value),
                    }))
                  }
                />
                <span className="text-muted-foreground">—</span>
                <Input
                  type="number"
                  min="0"
                  aria-label="Maximum sale price"
                  className="h-9 text-xs tabular-nums"
                  placeholder="Max"
                  value={filters.maxPrice ?? ""}
                  onChange={(event) =>
                    setFilters((current) => ({
                      ...current,
                      maxPrice: event.target.value === "" ? null : Number(event.target.value),
                    }))
                  }
                />
              </div>
            </div>
            <div className="flex items-end">
              <label className="flex h-9 w-full items-center justify-between rounded-lg border border-border px-3 text-xs font-medium">
                <span>Include archived</span>
                <Switch
                  checked={filters.includeArchived}
                  onCheckedChange={(checked) =>
                    setFilters((current) => ({ ...current, includeArchived: checked }))
                  }
                  aria-label="Include archived Not Used products"
                />
              </label>
            </div>
          </div>
          {activeChips.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-3">
              <span className="mr-1 text-[10px] font-semibold text-muted-foreground">
                Active filters
              </span>
              {activeChips.map((chip, index) => (
                <FilterChip
                  key={`${chip.label}-${index}`}
                  label={chip.label}
                  onRemove={chip.clear}
                />
              ))}
              <button
                type="button"
                onClick={() => setFilters(DEFAULT_FILTERS)}
                className="ml-auto inline-flex items-center gap-1 text-[10px] font-semibold text-primary hover:underline"
              >
                <FilterX className="size-3" />
                Clear filters
              </button>
            </div>
          )}
        </CardContent>
      </Card>

      {editMode && selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-primary/20 bg-primary/5 p-3">
          <span className="mr-1 text-xs font-semibold text-primary">
            {selectedIds.length} selected
          </span>
          <div className="flex items-center gap-1">
            <Input
              aria-label="Bulk price percentage"
              type="number"
              className="h-8 w-20 text-xs"
              value={bulkPercent}
              onChange={(event) => setBulkPercent(event.target.value)}
            />
            <span className="text-xs text-muted-foreground">%</span>
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              onClick={() =>
                patchSelected((product) => ({
                  price: Math.max(
                    0,
                    Math.round(product.price * (1 + Number(bulkPercent) / 100) * 100) / 100,
                  ),
                }))
              }
            >
              Bulk Price %
            </Button>
          </div>
          <div className="flex items-center gap-1">
            <Input
              aria-label="Bulk restock amount"
              type="number"
              min="0"
              className="h-8 w-20 text-xs"
              value={bulkRestock}
              onChange={(event) => setBulkRestock(event.target.value)}
            />
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              onClick={() =>
                patchSelected((product) => ({
                  stock: product.stock + Math.max(0, Number(bulkRestock)),
                }))
              }
            >
              <Plus className="size-3" />
              Bulk Restock
            </Button>
          </div>
          <select
            aria-label="Bulk status"
            className="h-8 rounded-md border border-input bg-background px-2 text-xs"
            onChange={(event) => {
              if (event.target.value)
                patchSelected(() => ({ status: event.target.value as ProductStatus }));
            }}
            defaultValue=""
          >
            <option value="" disabled>
              Set status…
            </option>
            {statusOptions.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto h-8"
            onClick={() => setSelectedIds([])}
          >
            Clear selection
          </Button>
        </div>
      )}

      {message && (
        <div
          role="status"
          className="flex items-center justify-between rounded-lg border border-primary/15 bg-primary/5 px-3 py-2 text-xs text-primary"
        >
          <span>{message}</span>
          <button type="button" onClick={() => setMessage("")} aria-label="Dismiss message">
            <X className="size-3.5" />
          </button>
        </div>
      )}

      <Tabs value={view} onValueChange={setView}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold tracking-tight">Catalog workspace</h2>
            <p className="mt-0.5 text-xs text-muted-foreground">
              {filtered.length.toLocaleString("en-IN")} matching rows ·{" "}
              {editMode ? "editing unlocked" : "changes protected in read-only mode"}
            </p>
          </div>
          <TabsList className="h-10 rounded-xl border border-border bg-card p-1">
            <TabsTrigger value="table" className="rounded-lg px-3 text-xs">
              SKU Table
            </TabsTrigger>
            <TabsTrigger value="grouped" className="rounded-lg px-3 text-xs">
              Grouped Parents
            </TabsTrigger>
            <TabsTrigger value="analytics" className="rounded-lg px-3 text-xs">
              Filtered Analytics
            </TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="table" className="mt-4 space-y-3">
          <Card className="overflow-hidden rounded-2xl border-border shadow-xs">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1260px] border-collapse text-left">
                <thead className="bg-muted/55">
                  <tr>
                    {editMode && (
                      <th className="w-10 px-4 py-3">
                        <input
                          aria-label="Select visible rows"
                          type="checkbox"
                          checked={
                            pageRows.length > 0 &&
                            pageRows.every((product) => selectedIds.includes(rowKey(product)))
                          }
                          onChange={(event) =>
                            setSelectedIds((current) =>
                              event.target.checked
                                ? [
                                    ...new Set([
                                      ...current,
                                      ...pageRows.map((product) => rowKey(product)),
                                    ]),
                                  ]
                                : current.filter(
                                    (id) => !pageRows.some((product) => rowKey(product) === id),
                                  ),
                            )
                          }
                        />
                      </th>
                    )}
                    <th className="px-4 py-3">{header("Product", "parent_product_name")}</th>
                    <th className="px-3 py-3">{header("Item code", "item_code")}</th>
                    <th className="px-3 py-3">{header("Category / sub", "category")}</th>
                    <th className="px-3 py-3">{header("Pack size", "quantity")}</th>
                    <th className="px-3 py-3 text-right">{header("Sale price", "price")}</th>
                    <th className="px-3 py-3 text-right">{header("MRP", "mrp_price")}</th>
                    <th className="px-3 py-3 text-right">Discount</th>
                    <th className="px-3 py-3">{header("Stock", "stock")}</th>
                    <th className="px-3 py-3">{header("Status", "status")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {pageRows.map((product) => {
                    const key = rowKey(product);
                    return (
                      <tr key={key} className="transition-colors hover:bg-muted/30">
                        {editMode && (
                          <td className="px-4 py-3">
                            <input
                              aria-label={`Select ${product.item_code}`}
                              type="checkbox"
                              checked={selectedIds.includes(key)}
                              onChange={() => toggleSelected(key)}
                            />
                          </td>
                        )}
                        <td className="min-w-[220px] px-4 py-3">
                          <button
                            type="button"
                            onClick={() => setDetailId(key)}
                            className="text-left"
                          >
                            <span className="block max-w-[240px] truncate text-xs font-semibold text-foreground hover:text-primary">
                              {product.parent_product_name}
                            </span>
                            <span className="mt-1 block max-w-[240px] truncate text-[10px] text-muted-foreground">
                              {product.child_product_name || "—"}
                              {product.hindi_alias ? ` · ${product.hindi_alias}` : ""}
                            </span>
                          </button>
                        </td>
                        <td className="px-3 py-3">
                          <span className="font-mono text-[10px] tabular-nums text-muted-foreground">
                            {product.item_code || `Row ${product.row_idx ?? "—"}`}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          <span className="block text-[11px] font-medium">{product.category}</span>
                          <span className="mt-0.5 block text-[10px] text-muted-foreground">
                            {product.sub_category}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          <span className="text-xs tabular-nums">
                            {product.quantity} {product.unit}
                          </span>
                          {product.normalized_size && (
                            <Badge
                              variant="secondary"
                              className="ml-1.5 rounded-full px-1.5 py-0 text-[9px]"
                            >
                              {product.normalized_size}
                            </Badge>
                          )}
                        </td>
                        <td className="px-3 py-3 text-right">
                          {editMode ? (
                            <input
                              aria-label={`Sale price ${product.item_code}`}
                              type="number"
                              min="0"
                              value={product.price}
                              onChange={(event) =>
                                updateProduct(key, { price: Number(event.target.value) })
                              }
                              className="h-8 w-20 rounded-md border border-input bg-background px-2 text-right text-xs tabular-nums outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
                            />
                          ) : (
                            <span className="text-xs font-semibold tabular-nums">
                              {currency(product.price)}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-right">
                          {editMode ? (
                            <input
                              aria-label={`MRP ${product.item_code}`}
                              type="number"
                              min="0"
                              value={product.mrp_price}
                              onChange={(event) =>
                                updateProduct(key, { mrp_price: Number(event.target.value) })
                              }
                              className="h-8 w-20 rounded-md border border-input bg-background px-2 text-right text-xs tabular-nums outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
                            />
                          ) : (
                            <span className="text-xs tabular-nums text-muted-foreground">
                              {currency(product.mrp_price)}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-right">
                          <span className="text-xs tabular-nums text-primary">
                            {product.price > product.mrp_price ? (
                              <span className="inline-flex items-center gap-1 text-destructive">
                                <AlertTriangle className="size-3" />
                                Anomaly
                              </span>
                            ) : (
                              `${discountPercent(product)}%`
                            )}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          {editMode ? (
                            <input
                              aria-label={`Stock ${product.item_code}`}
                              type="number"
                              value={product.stock}
                              onChange={(event) =>
                                updateProduct(key, { stock: Number(event.target.value) })
                              }
                              className="h-8 w-24 rounded-md border border-input bg-background px-2 text-xs tabular-nums outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
                            />
                          ) : (
                            stockBadge(product.stock)
                          )}
                        </td>
                        <td className="px-3 py-3">
                          {editMode ? (
                            <select
                              aria-label={`Status ${product.item_code}`}
                              value={product.status}
                              onChange={(event) =>
                                updateProduct(key, { status: event.target.value as ProductStatus })
                              }
                              className="h-8 rounded-md border border-input bg-background px-2 text-xs"
                            >
                              {statusOptions.map((s) => (
                                <option key={s} value={s}>
                                  {s}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <Badge
                              variant="outline"
                              className={cn(
                                "rounded-full text-[10px]",
                                product.status === "Enabled" || product.status === "Active"
                                  ? "border-primary/20 bg-primary/5 text-primary"
                                  : product.status === "Draft"
                                    ? "border-warning/20 bg-warning/5 text-warning-foreground"
                                    : "border-border bg-muted text-muted-foreground",
                              )}
                            >
                              {product.status}
                            </Badge>
                          )}
                          {editMode && (product.price > product.mrp_price || product.stock < 0) && (
                            <span className="mt-1 block text-[9px] text-destructive">
                              {product.price > product.mrp_price
                                ? "Price exceeds MRP"
                                : "Stock cannot be negative"}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {pageRows.length === 0 && (
              <div className="py-16 text-center">
                <div className="mx-auto grid size-11 place-items-center rounded-2xl bg-muted text-muted-foreground">
                  <Search className="size-5" />
                </div>
                <p className="mt-3 text-sm font-semibold">No catalog rows match</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Try clearing a filter or broadening your search.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-4"
                  onClick={() => setFilters(DEFAULT_FILTERS)}
                >
                  Clear filters
                </Button>
              </div>
            )}
            <div className="flex items-center justify-between border-t border-border/70 px-4 py-3">
              <span className="text-[11px] text-muted-foreground">
                Showing{" "}
                <span className="font-semibold tabular-nums text-foreground">
                  {sorted.length ? (currentPage - 1) * pageSize + 1 : 0}–
                  {Math.min(currentPage * pageSize, sorted.length)}
                </span>{" "}
                of{" "}
                <span className="font-semibold tabular-nums text-foreground">
                  {sorted.length.toLocaleString("en-IN")}
                </span>{" "}
                SKUs
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="icon"
                  className="size-8"
                  disabled={currentPage <= 1}
                  aria-label="Previous page"
                  onClick={() => setPage((value) => Math.max(1, value - 1))}
                >
                  <ChevronLeft className="size-4" />
                </Button>
                <span className="min-w-16 text-center text-[11px] tabular-nums text-muted-foreground">
                  Page {currentPage} / {pageCount}
                </span>
                <Button
                  variant="outline"
                  size="icon"
                  className="size-8"
                  disabled={currentPage >= pageCount}
                  aria-label="Next page"
                  onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
                >
                  <ChevronRight className="size-4" />
                </Button>
              </div>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="grouped" className="mt-4">
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            {Object.entries(
              filtered.reduce<Record<string, CatalogProduct[]>>((groups, product) => {
                (groups[product.parent_product_name] ??= []).push(product);
                return groups;
              }, {}),
            )
              .slice(0, 30)
              .map(([name, variants]) => (
                <details
                  key={name}
                  open
                  className="group rounded-2xl border border-border bg-card shadow-xs"
                >
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-4">
                    <div className="min-w-0">
                      <span className="block truncate text-sm font-semibold">{name}</span>
                      <span className="mt-1 block text-[10px] text-muted-foreground">
                        {variants[0]?.category} · {variants.length} variant
                        {variants.length === 1 ? "" : "s"}
                      </span>
                    </div>
                    <Badge variant="secondary" className="shrink-0 rounded-full">
                      {variants.length} SKUs
                    </Badge>
                  </summary>
                  <div className="grid gap-2 border-t border-border/70 p-3 sm:grid-cols-2">
                    {variants.map((variant) => {
                      const vKey = rowKey(variant);
                      return (
                        <button
                          key={vKey}
                          type="button"
                          onClick={() => setDetailId(vKey)}
                          className="rounded-xl border border-border/80 bg-muted/25 p-3 text-left transition-colors hover:border-primary/30 hover:bg-primary/5"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="text-xs font-semibold">
                              {variant.child_product_name || `${variant.quantity} ${variant.unit}`}
                            </span>
                            {stockBadge(variant.stock)}
                          </div>
                          <div className="mt-3 flex items-center justify-between text-[11px]">
                            <span className="font-mono text-muted-foreground">
                              {variant.item_code || `Row ${variant.row_idx}`}
                            </span>
                            <span className="font-semibold tabular-nums">
                              {currency(variant.price)}{" "}
                              <span className="font-normal text-muted-foreground">
                                / {currency(variant.mrp_price)}
                              </span>
                            </span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </details>
              ))}
          </div>
        </TabsContent>

        <TabsContent value="analytics" className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Kpi
              title="Filtered SKUs"
              value={filtered.length.toLocaleString("en-IN")}
              note="Current slice"
            />
            <Kpi
              title="Average sale price"
              value={currency(averagePrice)}
              note="Across filtered items"
            />
            <Kpi
              title="Average discount"
              value={`${averageDiscount.toFixed(1)}%`}
              note="Price vs. MRP"
            />
            <Kpi
              title="Out of stock"
              value={outOfStock.toLocaleString("en-IN")}
              note="Needs replenishment"
              tone={outOfStock ? "warning" : "normal"}
            />
          </div>
          <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
            <Card className="rounded-2xl border-border shadow-xs">
              <CardHeader className="pb-0">
                <CardTitle className="text-sm">Category distribution</CardTitle>
                <p className="text-[11px] text-muted-foreground">
                  Top categories in this filtered slice
                </p>
              </CardHeader>
              <CardContent className="pt-4">
                <div className="h-[290px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={categoryData}
                      layout="vertical"
                      margin={{ top: 4, right: 12, left: 18, bottom: 4 }}
                    >
                      <CartesianGrid
                        stroke="var(--border)"
                        strokeDasharray="3 3"
                        horizontal={false}
                      />
                      <XAxis
                        type="number"
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        type="category"
                        dataKey="name"
                        width={114}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <Tooltip
                        cursor={{ fill: "var(--muted)" }}
                        contentStyle={{
                          borderRadius: 12,
                          borderColor: "var(--border)",
                          background: "var(--card)",
                          fontSize: 11,
                        }}
                      />
                      <Bar
                        dataKey="count"
                        name="SKUs"
                        fill="var(--chart-1)"
                        radius={[0, 6, 6, 0]}
                        barSize={18}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>
            <Card className="rounded-2xl border-border shadow-xs">
              <CardHeader className="flex flex-row items-start justify-between gap-2">
                <div>
                  <CardTitle className="text-sm">Stock health</CardTitle>
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    Operational availability mix
                  </p>
                </div>
                <label className="flex items-center gap-2 text-[10px] text-muted-foreground">
                  <Switch
                    checked={excludeSentinel}
                    onCheckedChange={setExcludeSentinel}
                    aria-label="Exclude unlimited sentinel rows"
                  />
                  Exclude sentinel
                </label>
              </CardHeader>
              <CardContent>
                <div className="h-[250px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={stockData}
                        dataKey="value"
                        nameKey="name"
                        innerRadius={66}
                        outerRadius={92}
                        paddingAngle={3}
                        stroke="var(--card)"
                        strokeWidth={3}
                      >
                        {stockData.map((item) => (
                          <Cell key={item.name} fill={item.color} />
                        ))}
                      </Pie>
                      <Tooltip
                        contentStyle={{
                          borderRadius: 12,
                          borderColor: "var(--border)",
                          background: "var(--card)",
                          fontSize: 11,
                        }}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
                <div className="space-y-2">
                  {stockData.map((item) => (
                    <div key={item.name} className="flex items-center gap-2 text-[11px]">
                      <span
                        className="size-2 rounded-full"
                        style={{ backgroundColor: item.color }}
                      />
                      <span className="flex-1 text-muted-foreground">{item.name}</span>
                      <span className="font-semibold tabular-nums">
                        {item.value.toLocaleString("en-IN")}
                      </span>
                      <span className="w-10 text-right text-muted-foreground tabular-nums">
                        {visibleForStock.length
                          ? Math.round((item.value / visibleForStock.length) * 100)
                          : 0}
                        %
                      </span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </TabsContent>
      </Tabs>

      <Sheet
        open={Boolean(selectedProduct)}
        onOpenChange={(open) => {
          if (!open) setDetailId(null);
        }}
      >
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-[520px]">
          <SheetHeader className="pr-8 text-left">
            <div className="mb-1 flex items-center gap-2">
              <Badge variant="outline" className="font-mono text-[10px]">
                {selectedProduct?.item_code || `Row ${selectedProduct?.row_idx ?? ""}`}
              </Badge>
              <Badge
                variant="outline"
                className={cn(
                  "text-[10px]",
                  selectedProduct?.status === "Enabled" || selectedProduct?.status === "Active"
                    ? "border-primary/20 bg-primary/5 text-primary"
                    : "",
                )}
              >
                {selectedProduct?.status}
              </Badge>
            </div>
            <SheetTitle className="text-xl">{selectedProduct?.parent_product_name}</SheetTitle>
            <SheetDescription>
              {selectedProduct?.child_product_name || "—"} · {selectedProduct?.category} /{" "}
              {selectedProduct?.sub_category}
            </SheetDescription>
          </SheetHeader>
          {selectedProduct && (
            <div className="mt-6 space-y-5">
              <div className="grid grid-cols-2 gap-3">
                {(
                  [
                    ["Excel row", selectedProduct.row_idx ? `Row ${selectedProduct.row_idx}` : "—"],
                    ["Product ID", selectedProduct.product_id],
                    [
                      "Hindi / English alias",
                      selectedProduct.hindi_alias || selectedProduct.english_alias || "—",
                    ],
                    ["Brand", selectedProduct.brand || "—"],
                    ["Quantity", `${selectedProduct.quantity} ${selectedProduct.unit}`],
                    ["Product type", selectedProduct.product_type],
                  ] as const
                ).map(([label, value]) => (
                  <div key={label} className="rounded-xl border border-border bg-muted/25 p-3">
                    <p className="text-[9px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
                      {label}
                    </p>
                    <p className="mt-1.5 break-words text-xs font-medium">{value}</p>
                  </div>
                ))}
              </div>
              <div className="rounded-xl border border-border p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-xs font-semibold">Price & availability</h3>
                  {editMode ? (
                    <Badge className="text-[9px]">Edit enabled</Badge>
                  ) : (
                    <Badge variant="secondary" className="text-[9px]">
                      Read-only
                    </Badge>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <DetailField
                    label="Sale price"
                    value={selectedProduct.price}
                    disabled={!editMode}
                    onChange={(value) => updateProduct(rowKey(selectedProduct), { price: value })}
                  />
                  <DetailField
                    label="MRP"
                    value={selectedProduct.mrp_price}
                    disabled={!editMode}
                    onChange={(value) =>
                      updateProduct(rowKey(selectedProduct), { mrp_price: value })
                    }
                  />
                  <DetailField
                    label="Stock"
                    value={selectedProduct.stock}
                    disabled={!editMode}
                    onChange={(value) => updateProduct(rowKey(selectedProduct), { stock: value })}
                  />
                  <label className="flex flex-col gap-1 text-[10px] font-medium text-muted-foreground">
                    Status
                    <select
                      disabled={!editMode}
                      value={selectedProduct.status}
                      onChange={(event) =>
                        updateProduct(rowKey(selectedProduct), {
                          status: event.target.value as ProductStatus,
                        })
                      }
                      className="h-9 rounded-md border border-input bg-background px-2 text-xs text-foreground disabled:opacity-70"
                    >
                      {statusOptions.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {selectedProduct.price > selectedProduct.mrp_price && (
                  <p className="mt-3 flex items-center gap-1.5 text-[11px] text-destructive">
                    <AlertTriangle className="size-3.5" />
                    Sale price is above MRP; review before saving.
                  </p>
                )}
                {selectedProduct.stock < 0 && (
                  <p className="mt-3 flex items-center gap-1.5 text-[11px] text-destructive">
                    <AlertTriangle className="size-3.5" />
                    Stock cannot be negative.
                  </p>
                )}
              </div>
              <div className="rounded-xl bg-primary/5 p-4">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="text-muted-foreground">Discount from MRP</span>
                  <span className="font-semibold text-primary tabular-nums">
                    {discountPercent(selectedProduct)}%
                  </span>
                </div>
                <Progress value={discountPercent(selectedProduct)} className="mt-2 h-1.5" />
              </div>
              <Button
                variant="outline"
                className="w-full"
                onClick={() =>
                  void exportRows(
                    "csv",
                    [selectedProduct],
                    `${selectedProduct.item_code || selectedProduct.product_id}.csv`,
                    "filtered",
                  )
                }
              >
                <Download className="size-4" />
                Export this SKU
              </Button>
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}

function Kpi({
  title,
  value,
  note,
  tone = "normal",
}: {
  title: string;
  value: string;
  note: string;
  tone?: "normal" | "warning";
}) {
  return (
    <Card className="rounded-2xl border-border shadow-xs">
      <CardContent className="p-4">
        <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
          {title}
        </p>
        <p
          className={cn(
            "mt-2 text-2xl font-semibold tracking-tight tabular-nums",
            tone === "warning" && "text-warning-foreground",
          )}
        >
          {value}
        </p>
        <p className="mt-1 text-[10px] text-muted-foreground">{note}</p>
      </CardContent>
    </Card>
  );
}

function DetailField({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string;
  value: number;
  disabled: boolean;
  onChange: (value: number) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-[10px] font-medium text-muted-foreground">
      {label}
      <input
        type="number"
        min={label === "Stock" ? undefined : 0}
        disabled={disabled}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        className="h-9 rounded-md border border-input bg-background px-2 text-xs tabular-nums text-foreground outline-hidden focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-70"
      />
    </label>
  );
}
