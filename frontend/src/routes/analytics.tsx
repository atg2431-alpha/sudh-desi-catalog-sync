import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { PlannedModulePage } from "@/components/planned-module-page";

export const Route = createFileRoute("/analytics")({
  component: () => (
    <AppShell>
      <PlannedModulePage
        title="Margin Analytics"
        subtitle="Analyze Farmer Cost Price vs. Sale Price vs. MRP margins across deliveries and categories."
        highlights={[
          "Track procurement cost volatility across recurring Farmer Extract uploads.",
          "Flag low-margin SKUs and category-level discount spreads.",
          "Export margin reports alongside catalog snapshots.",
        ]}
      />
    </AppShell>
  ),
});
