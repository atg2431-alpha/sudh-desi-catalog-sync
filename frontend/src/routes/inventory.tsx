import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { InventoryPage } from "@/components/inventory-page";

export const Route = createFileRoute("/inventory")({
  component: () => (
    <AppShell>
      <InventoryPage />
    </AppShell>
  ),
});
