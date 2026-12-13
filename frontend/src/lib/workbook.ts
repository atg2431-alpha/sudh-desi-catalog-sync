import * as XLSX from "xlsx";

import type { CatalogProduct } from "@/types/catalog";

const MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export function catalogWorkbookBlob(
  products: CatalogProduct[],
  sheetName = "Product Details",
): Blob {
  const workbook = XLSX.utils.book_new();
  const sheet = XLSX.utils.json_to_sheet(products);
  XLSX.utils.book_append_sheet(workbook, sheet, sheetName.slice(0, 31));
  const data = XLSX.write(workbook, { bookType: "xlsx", type: "array" }) as ArrayBuffer;
  return new Blob([data], { type: MIME_XLSX });
}

export function catalogCsvBlob(products: CatalogProduct[]): Blob {
  const sheet = XLSX.utils.json_to_sheet(products);
  return new Blob([XLSX.utils.sheet_to_csv(sheet)], { type: "text/csv;charset=utf-8" });
}

export async function parseCatalogWorkbook(file: File): Promise<CatalogProduct[]> {
  const workbook = XLSX.read(await file.arrayBuffer(), { type: "array", cellDates: false });
  const firstSheet = workbook.SheetNames[0];
  if (!firstSheet) return [];
  const rows = XLSX.utils.sheet_to_json<Record<string, unknown>>(workbook.Sheets[firstSheet]!, {
    defval: "",
  });
  return rows.map((row, index) => {
    const read = (...keys: string[]) => {
      for (const key of keys) {
        const found = Object.keys(row).find(
          (candidate) =>
            candidate.toLowerCase().replace(/[^a-z0-9]/g, "") ===
            key.toLowerCase().replace(/[^a-z0-9]/g, ""),
        );
        if (found) return row[found];
      }
      return "";
    };
    const text = (value: unknown) => String(value ?? "").trim();
    const number = (value: unknown, fallback: number) => {
      const parsed = Number(value);
      return Number.isFinite(parsed) ? parsed : fallback;
    };
    const parent =
      text(read("parent_product_name", "product_name", "name")) || `Imported item ${index + 1}`;
    const type =
      text(read("type", "product_type")) === "simple_product" ? "simple_product" : "child_product";
    const statusText = text(read("status"));
    const status =
      statusText === "Not Used" || statusText === "Draft" || statusText === "Enabled"
        ? statusText
        : "Active";
    return {
      row_idx: index + 2,
      product_id: text(read("product_id")) || `IMPORT-${String(index + 1).padStart(4, "0")}`,
      item_code:
        text(read("item_code", "sku")) || `IMPORT-SKU-${String(index + 1).padStart(4, "0")}`,
      parent_product_name: parent,
      child_product_name: text(read("child_product_name", "variant", "pack_size")) || parent,
      hindi_alias: text(read("hindi_alias")),
      english_alias: text(read("english_alias", "alias")),
      category: text(read("category")) || "Uncategorized",
      sub_category: text(read("sub_category", "subcategory")) || "Other",
      quantity: number(read("quantity"), 1),
      unit: text(read("unit")) || "Piece",
      price: number(read("price", "sale_price"), 0),
      mrp_price: number(read("mrp_price", "mrp"), 0),
      stock: number(read("stock", "quantity_in_stock"), 0),
      status,
      product_type: type,
      brand: text(read("brand")) || "Sudh Desi",
    } satisfies CatalogProduct;
  });
}
