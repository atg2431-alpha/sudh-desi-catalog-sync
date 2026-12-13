import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { PlannedModulePage } from "@/components/planned-module-page";

export const Route = createFileRoute("/onboarding")({
  component: () => (
    <AppShell>
      <PlannedModulePage
        title="SKU Onboarding"
        subtitle="Promote unmatched Farmer Extract items (such as Cauliflower, Lettuce Green, Mint Leaves, and Beetroot Ooty) into formatted catalog SKUs."
        highlights={[
          "Auto-import UNMATCHED items directly from any Inventory Update sync run.",
          "Pre-fill parent/child product names, canonical pack sizes, and initial stock from Farmer Extract deliveries.",
          "Append approved SKUs directly into the master Product Details workbook.",
        ]}
      />
    </AppShell>
  ),
});
