import { createFileRoute } from "@tanstack/react-router";

import { AppShell } from "@/components/app-shell";
import { InventoryPage } from "@/components/inventory-page";

export const Route = createFileRoute("/")({
  component: () => (
    <AppShell>
      <InventoryPage />
    </AppShell>
  ),
});
