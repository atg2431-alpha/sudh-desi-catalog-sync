import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { PlannedModulePage } from "@/components/planned-module-page";

export const Route = createFileRoute("/audits")({
  component: () => (
    <AppShell>
      <PlannedModulePage
        title="Data Hygiene & Audits"
        subtitle="Audit and clean pricing inversions, category/brand mismatches, malformed units, and duplicate SKU identifiers."
        highlights={[
          "Inspect and bulk-fix rows where Sale Price exceeds MRP (2 items detected in current catalog).",
          "Reconcile 115 rows marked Category='Not Used' while carrying Brand='Sudh Desi' and Status='Enabled'.",
          "Standardize malformed units (such as '250gm' in the unit column) and flag duplicate product_id / item_code entries.",
        ]}
      />
    </AppShell>
  ),
});
