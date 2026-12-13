import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { PlannedModulePage } from "@/components/planned-module-page";

export const Route = createFileRoute("/history")({
  component: () => (
    <AppShell>
      <PlannedModulePage
        title="Sync History"
        subtitle="Audit trail of past Inventory Update runs, manual review decisions, and catalog mutations with snapshot rollback."
        highlights={[
          "Inspect every historical Farmer Extract reconciliation run with timestamps and operator overrides.",
          "Download historical Updated_Product_Details.xlsx and Reconciliation_Report.xlsx archives.",
          "One-click restore to a prior catalog snapshot before a batch edit.",
        ]}
      />
    </AppShell>
  ),
});
