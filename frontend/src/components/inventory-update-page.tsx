import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  LockKeyhole,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Upload,
} from "lucide-react";

import { useOperations } from "@/components/app-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { MOCK_CATALOG } from "@/data/mockCatalog";
import { applySyncToInventory, downloadSyncFile, resolveSyncItem, runCatalogSync } from "@/lib/api";
import type { SyncRunResult } from "@/types/catalog";
import { cn } from "@/lib/utils";

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function InventoryUpdatePage() {
  const { apiBaseUrl, connected, health, editMode, setEditMode } = useOperations();
  const [stockRule, setStockRule] = useState<"count_of_pack" | "delivered_qty">("count_of_pack");
  const [localEmbeddings, setLocalEmbeddings] = useState(true);
  const [escalateFlagged, setEscalateFlagged] = useState(false);
  const [builtInAssignments, setBuiltInAssignments] = useState(true);
  const [farmerFile, setFarmerFile] = useState<File | undefined>(undefined);
  const [productFile, setProductFile] = useState<File | undefined>(undefined);

  useEffect(() => {
    if (!health) return;
    if (health.embeddings_enabled === false) {
      setLocalEmbeddings(false);
    }
    if (health.llm_configured?.gemini || health.llm_configured?.openai) {
      setEscalateFlagged(true);
    }
  }, [health]);

  const [running, setRunning] = useState(false);
  const [syncResult, setSyncResult] = useState<SyncRunResult | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  const handleRunSync = async () => {
    setErrorMessage("");
    setStatusMessage("");
    if (!builtInAssignments && !farmerFile) {
      setErrorMessage("Please upload a Farmer Extract (.xls or .xlsx) workbook first.");
      return;
    }
    setRunning(true);
    try {
      const { result, connected: ok } = await runCatalogSync(apiBaseUrl, {
        stockRule,
        localEmbeddings,
        escalateFlagged,
        builtInAssignments,
        ...(farmerFile ? { farmerFile } : {}),
        ...(productFile ? { productFile } : {}),
      });
      setSyncResult(result);
      setStatusMessage(
        ok
          ? "Catalog sync completed via FastAPI AI matcher."
          : "Showing demo sync preview (start the FastAPI backend for live Excel matching).",
      );
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to run catalog sync.");
    } finally {
      setRunning(false);
    }
  };

  const handleResolveReview = async (
    farmerProduct: string,
    chosenRow: number | null,
    chosenLabel: string,
  ) => {
    if (!syncResult) return;
    const { result: updated, connected: ok } = await resolveSyncItem(
      apiBaseUrl,
      syncResult.runId,
      farmerProduct,
      chosenRow,
    );
    if (ok && updated) {
      setSyncResult(updated);
      setStatusMessage(`Updated manual decision for '${farmerProduct}'.`);
      return;
    }
    setSyncResult((prev) =>
      prev
        ? {
            ...prev,
            reviews: prev.reviews.map((rev) =>
              rev.farmerProduct === farmerProduct
                ? {
                    ...rev,
                    resolved: chosenRow === null ? null : chosenLabel,
                    resolvedRow: chosenRow,
                  }
                : rev,
            ),
          }
        : prev,
    );
    setStatusMessage(`Selected '${chosenLabel}' for '${farmerProduct}'.`);
  };

  const handleApplyToActiveInventory = async () => {
    if (!syncResult) return;
    if (!editMode) {
      setErrorMessage(
        "Switch to Edit Mode before applying sync updates to the active Inventory Explorer.",
      );
      return;
    }
    setErrorMessage("");
    const { applied, connected: ok } = await applySyncToInventory(
      apiBaseUrl,
      syncResult.runId,
      editMode,
    );
    setSyncResult((prev) => (prev ? { ...prev, appliedToInventory: true } : prev));
    setStatusMessage(
      ok
        ? `Applied ${applied} SKU update${applied === 1 ? "" : "s"} to the active backend catalog. Open Inventory Explorer to review.`
        : "Marked updates applied in demo session; connect FastAPI backend to persist changes.",
    );
  };

  const handleDownload = async (type: "updated-product" | "reconciliation-report") => {
    if (!syncResult) return;
    const { blob } = await downloadSyncFile(apiBaseUrl, syncResult.runId, type, MOCK_CATALOG);
    triggerDownload(
      blob,
      type === "updated-product" ? "Updated_Product_Details.xlsx" : "Reconciliation_Report.xlsx",
    );
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-4 xl:flex-row xl:items-end">
        <div>
          <div className="mb-2 flex items-center gap-2">
            <span className="rounded-full border border-primary/15 bg-primary/5 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-primary">
              AI Synchronization
            </span>
            <span className="text-[11px] text-muted-foreground">
              {connected ? "Connected to Python matcher" : "Demo preview mode"}
            </span>
          </div>
          <h1 className="text-3xl font-semibold tracking-tight text-foreground">
            Inventory Update (Farmer Sync)
          </h1>
          <p className="mt-1.5 max-w-2xl text-sm text-muted-foreground">
            Reconcile incoming Farmer Extract sheets against the Product Details catalog with
            pack-size guardrails and Human-in-the-Loop ambiguity review.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge
            variant="outline"
            className={cn(
              "rounded-full px-3 py-1 text-[11px]",
              editMode
                ? "border-primary/25 bg-primary/5 text-primary"
                : "border-border bg-muted/50 text-muted-foreground",
            )}
          >
            {editMode ? "Edit Mode Enabled" : "Read-Only Mode"}
          </Badge>
          {!editMode && (
            <Button variant="outline" size="sm" onClick={() => setEditMode(true)}>
              <LockKeyhole className="size-3.5" />
              Unlock Edit Mode
            </Button>
          )}
        </div>
      </section>

      <Card className="rounded-2xl border-border shadow-xs">
        <CardHeader className="border-b border-border/70 px-6 py-4">
          <CardTitle className="text-base font-semibold">Sync configuration</CardTitle>
          <p className="mt-1 text-xs text-muted-foreground">
            Configure stock rules, matching engines, and source Excel workbooks before running
            reconciliation.
          </p>
        </CardHeader>
        <CardContent className="space-y-5 p-6">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
            <label className="flex flex-col gap-1.5 rounded-xl border border-border bg-muted/20 p-3.5">
              <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                Stock increment rule
              </span>
              <select
                value={stockRule}
                onChange={(event) =>
                  setStockRule(event.target.value as "count_of_pack" | "delivered_qty")
                }
                className="mt-1 h-9 rounded-lg border border-input bg-background px-2.5 text-xs font-medium text-foreground outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
              >
                <option value="count_of_pack">count_of_pack (Delivered ÷ Pack Size)</option>
                <option value="delivered_qty">delivered_qty (Raw delivered quantity)</option>
              </select>
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/20 p-3.5">
              <div>
                <p className="text-xs font-semibold text-foreground">Local semantic embeddings</p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  {health?.embeddings_enabled === false
                    ? "Skipped on cloud deploy (using lexical + TF-IDF)"
                    : "all-mpnet-base-v2 + TF-IDF"}
                </p>
              </div>
              <Switch
                checked={localEmbeddings}
                disabled={health?.embeddings_enabled === false}
                onCheckedChange={setLocalEmbeddings}
                aria-label="Use local semantic embeddings"
              />
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/20 p-3.5">
              <div>
                <p className="text-xs font-semibold text-foreground">
                  Escalate flagged items to LLM
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Uses GEMINI_API_KEY / OPENAI_API_KEY
                </p>
              </div>
              <Switch
                checked={escalateFlagged}
                onCheckedChange={setEscalateFlagged}
                aria-label="Escalate flagged items to LLM"
              />
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl border border-border bg-muted/20 p-3.5">
              <div>
                <p className="text-xs font-semibold text-foreground">
                  Use built-in assignment files
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Test with sample Farmer + Product sheets
                </p>
              </div>
              <Switch
                checked={builtInAssignments}
                onCheckedChange={setBuiltInAssignments}
                aria-label="Use built-in assignment files"
              />
            </label>
          </div>

          {!builtInAssignments && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-border bg-muted/20 p-5 text-center transition-colors hover:border-primary/40">
                <Upload className="size-5 text-primary" />
                <span className="mt-2 text-xs font-semibold">
                  Farmer Extract Excel (.xls / .xlsx) *
                </span>
                <span className="mt-1 text-[11px] text-muted-foreground">
                  {farmerFile ? farmerFile.name : "Click to choose incoming Farmer Extract sheet"}
                </span>
                <input
                  type="file"
                  accept=".xls,.xlsx"
                  className="sr-only"
                  onChange={(e) => setFarmerFile(e.currentTarget.files?.[0])}
                />
              </label>

              <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-border bg-muted/20 p-5 text-center transition-colors hover:border-primary/40">
                <FileSpreadsheet className="size-5 text-muted-foreground" />
                <span className="mt-2 text-xs font-semibold">Product Details Excel (Optional)</span>
                <span className="mt-1 text-[11px] text-muted-foreground">
                  {productFile
                    ? productFile.name
                    : "Leave blank to sync against active Inventory Explorer catalog"}
                </span>
                <input
                  type="file"
                  accept=".xls,.xlsx"
                  className="sr-only"
                  onChange={(e) => setProductFile(e.currentTarget.files?.[0])}
                />
              </label>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <Button
              onClick={() => void handleRunSync()}
              disabled={running}
              className="min-w-[180px]"
            >
              <RefreshCw className={cn("size-4", running && "animate-spin")} />
              {running ? "Running AI Matcher…" : "Run Catalog Sync"}
            </Button>
            {errorMessage && (
              <p className="flex items-center gap-1.5 text-xs font-medium text-destructive">
                <AlertTriangle className="size-4" />
                {errorMessage}
              </p>
            )}
            {statusMessage && !errorMessage && (
              <p className="flex items-center gap-1.5 text-xs font-medium text-primary">
                <Sparkles className="size-4" />
                {statusMessage}
              </p>
            )}
          </div>
        </CardContent>
      </Card>

      {syncResult && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            <SyncKpi label="Catalog SKUs" value={syncResult.catalogCount} />
            <SyncKpi label="Farmer items" value={syncResult.farmerCount} />
            <SyncKpi label="Auto-matched" value={syncResult.updates.length} tone="primary" />
            <SyncKpi
              label="Manual review"
              value={syncResult.reviews.filter((r) => !r.resolved).length}
              tone={syncResult.reviews.some((r) => !r.resolved) ? "warning" : "primary"}
            />
            <SyncKpi label="Unmatched" value={syncResult.unmatched.length} />
          </div>

          <Tabs defaultValue="auto">
            <TabsList className="h-10 rounded-xl border border-border bg-card p-1">
              <TabsTrigger value="auto" className="rounded-lg px-3 text-xs">
                Auto-Matched ({syncResult.updates.length})
              </TabsTrigger>
              <TabsTrigger value="review" className="rounded-lg px-3 text-xs">
                Manual Review ({syncResult.reviews.length})
              </TabsTrigger>
              <TabsTrigger value="unmatched" className="rounded-lg px-3 text-xs">
                Unmatched ({syncResult.unmatched.length})
              </TabsTrigger>
              <TabsTrigger value="issues" className="rounded-lg px-3 text-xs">
                Data Quality ({syncResult.issues.length})
              </TabsTrigger>
            </TabsList>

            <TabsContent value="auto" className="mt-4">
              <Card className="overflow-hidden rounded-2xl border-border shadow-xs">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[980px] border-collapse text-left">
                    <thead className="bg-muted/55 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                      <tr>
                        <th className="px-4 py-3">Farmer Product</th>
                        <th className="px-3 py-3">Row</th>
                        <th className="px-3 py-3">Matched Catalog SKU</th>
                        <th className="px-3 py-3">Sale Price</th>
                        <th className="px-3 py-3">MRP</th>
                        <th className="px-3 py-3">Stock Update</th>
                        <th className="px-3 py-3 w-36">Confidence</th>
                        <th className="px-4 py-3">Explanation</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/70 text-xs">
                      {syncResult.updates.map((u) => (
                        <tr key={u.id} className="hover:bg-muted/25">
                          <td className="px-4 py-3 font-semibold">{u.farmerProduct}</td>
                          <td className="px-3 py-3 font-mono tabular-nums text-muted-foreground">
                            {u.catalogRow}
                          </td>
                          <td className="px-3 py-3 font-medium">{u.catalogSku}</td>
                          <td className="px-3 py-3 tabular-nums">
                            ₹{u.oldPrice} →{" "}
                            <span className="font-semibold text-primary">₹{u.newPrice}</span>
                          </td>
                          <td className="px-3 py-3 tabular-nums">
                            ₹{u.oldMrp} → <span className="font-semibold">₹{u.newMrp}</span>
                          </td>
                          <td className="px-3 py-3 tabular-nums">
                            {u.oldStock} + {u.stockDelta} ={" "}
                            <span className="font-semibold text-primary">{u.newStock}</span>
                          </td>
                          <td className="px-3 py-3">
                            <div className="flex items-center gap-2">
                              <Progress value={Math.round(u.confidence * 100)} className="h-1.5" />
                              <span className="text-[11px] font-semibold tabular-nums">
                                {Math.round(u.confidence * 100)}%
                              </span>
                            </div>
                          </td>
                          <td className="max-w-xs px-4 py-3 text-[11px] text-muted-foreground">
                            {u.explanation}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </TabsContent>

            <TabsContent value="review" className="mt-4 space-y-3">
              {syncResult.reviews.length === 0 ? (
                <Card className="rounded-2xl border-border p-8 text-center">
                  <CheckCircle2 className="mx-auto size-8 text-primary" />
                  <p className="mt-2 text-sm font-semibold">
                    No ambiguous items require manual review
                  </p>
                </Card>
              ) : (
                syncResult.reviews.map((rev) => (
                  <Card key={rev.id} className="rounded-2xl border-border shadow-xs">
                    <CardHeader className="pb-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <CardTitle className="text-base">{rev.farmerProduct}</CardTitle>
                          <p className="mt-1 text-xs text-muted-foreground">
                            Pack: {rev.quantity} · Sale: ₹{rev.salePrice} · MRP: ₹{rev.mrp}
                          </p>
                        </div>
                        <Badge
                          variant="outline"
                          className={cn(
                            "rounded-full text-[11px]",
                            rev.resolved
                              ? "border-primary/25 bg-primary/5 text-primary"
                              : "border-warning/35 bg-warning/10 text-warning-foreground",
                          )}
                        >
                          {rev.resolved ? "Resolved" : "Needs Review"}
                        </Badge>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-3">
                      {rev.reason && (
                        <div className="flex items-start gap-2 rounded-xl border border-warning/30 bg-warning/10 p-3 text-xs text-warning-foreground">
                          <ShieldAlert className="mt-0.5 size-4 shrink-0" />
                          <span>{rev.reason}</span>
                        </div>
                      )}
                      <label className="block">
                        <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                          Resolve '{rev.farmerProduct}'
                        </span>
                        <select
                          value={
                            rev.resolvedRow === undefined || rev.resolvedRow === null
                              ? ""
                              : String(rev.resolvedRow)
                          }
                          onChange={(event) => {
                            const val = event.target.value;
                            const chosenRow = val === "" ? null : Number(val);
                            const cand = rev.candidates.find(
                              (c) => (c.row === null ? "" : String(c.row)) === val,
                            );
                            void handleResolveReview(
                              rev.farmerProduct,
                              chosenRow,
                              cand?.label ?? "Keep Unmatched / Defer",
                            );
                          }}
                          className="mt-1.5 h-10 w-full rounded-xl border border-input bg-background px-3 text-xs font-medium text-foreground outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {rev.candidates.map((cand) => (
                            <option
                              key={cand.label}
                              value={cand.row === null ? "" : String(cand.row)}
                            >
                              {cand.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </CardContent>
                  </Card>
                ))
              )}
            </TabsContent>

            <TabsContent value="unmatched" className="mt-4">
              <Card className="overflow-hidden rounded-2xl border-border shadow-xs">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[820px] border-collapse text-left">
                    <thead className="bg-muted/55 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                      <tr>
                        <th className="px-4 py-3">Farmer Product</th>
                        <th className="px-3 py-3">Category</th>
                        <th className="px-3 py-3">Delivered</th>
                        <th className="px-3 py-3">Sale / MRP</th>
                        <th className="px-3 py-3">Closest Candidate</th>
                        <th className="px-4 py-3">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/70 text-xs">
                      {syncResult.unmatched.map((item) => (
                        <tr key={item.product} className="hover:bg-muted/25">
                          <td className="px-4 py-3 font-semibold">{item.product}</td>
                          <td className="px-3 py-3">{item.category ?? "—"}</td>
                          <td className="px-3 py-3 tabular-nums">{item.delivered ?? "—"}</td>
                          <td className="px-3 py-3 tabular-nums">{item.saleMrp ?? "—"}</td>
                          <td className="px-3 py-3 text-muted-foreground">
                            {item.closestCandidate || "—"}
                          </td>
                          <td className="px-4 py-3 text-[11px] text-muted-foreground">
                            {item.reason}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </TabsContent>

            <TabsContent value="issues" className="mt-4">
              <Card className="overflow-hidden rounded-2xl border-border shadow-xs">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[720px] border-collapse text-left">
                    <thead className="bg-muted/55 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground">
                      <tr>
                        <th className="px-4 py-3">Severity</th>
                        <th className="px-3 py-3">File</th>
                        <th className="px-3 py-3">Row</th>
                        <th className="px-3 py-3">Issue Type</th>
                        <th className="px-4 py-3">Details</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/70 text-xs">
                      {syncResult.issues.map((iss, idx) => (
                        <tr key={`${iss.issue}-${idx}`} className="hover:bg-muted/25">
                          <td className="px-4 py-3">
                            <Badge
                              variant="outline"
                              className={cn(
                                "text-[10px]",
                                iss.severity === "ERROR" &&
                                  "border-destructive/30 bg-destructive/10 text-destructive",
                                iss.severity === "WARNING" &&
                                  "border-warning/35 bg-warning/10 text-warning-foreground",
                                iss.severity === "INFO" &&
                                  "border-primary/20 bg-primary/5 text-primary",
                              )}
                            >
                              {iss.severity}
                            </Badge>
                          </td>
                          <td className="px-3 py-3 font-medium">{iss.file}</td>
                          <td className="px-3 py-3 font-mono tabular-nums">{iss.row ?? "—"}</td>
                          <td className="px-3 py-3 font-mono text-[11px]">{iss.issue}</td>
                          <td className="px-4 py-3 text-[11px] text-muted-foreground">
                            {iss.details}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </TabsContent>
          </Tabs>

          <Card className="rounded-2xl border-border bg-card shadow-xs">
            <CardContent className="flex flex-wrap items-center justify-between gap-3 p-5">
              <div>
                <p className="text-sm font-semibold">Apply & export deliverables</p>
                <p className="text-xs text-muted-foreground">
                  Manual review selections are automatically reflected in downloaded Excel
                  deliverables.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant={editMode ? "default" : "outline"}
                  onClick={() => void handleApplyToActiveInventory()}
                  disabled={syncResult.appliedToInventory}
                >
                  <CheckCircle2 className="size-4" />
                  {syncResult.appliedToInventory
                    ? "Applied to Active Catalog"
                    : "Apply Updates to Inventory"}
                </Button>
                <Button variant="outline" onClick={() => void handleDownload("updated-product")}>
                  <Download className="size-4" />
                  Updated Product (.xlsx)
                </Button>
                <Button
                  variant="outline"
                  onClick={() => void handleDownload("reconciliation-report")}
                >
                  <Download className="size-4" />
                  Reconciliation Report (.xlsx)
                </Button>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

function SyncKpi({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: number;
  tone?: "default" | "primary" | "warning";
}) {
  return (
    <Card className="rounded-2xl border-border shadow-xs">
      <CardContent className="p-4">
        <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-muted-foreground">
          {label}
        </p>
        <p
          className={cn(
            "mt-2 text-2xl font-semibold tabular-nums",
            tone === "primary" && "text-primary",
            tone === "warning" && "text-warning-foreground",
          )}
        >
          {value}
        </p>
      </CardContent>
    </Card>
  );
}
