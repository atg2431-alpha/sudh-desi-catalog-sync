import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { InventoryUpdatePage } from "@/components/inventory-update-page";

export const Route = createFileRoute("/inventory-update")({
  component: () => (
    <AppShell>
      <InventoryUpdatePage />
    </AppShell>
  ),
});
