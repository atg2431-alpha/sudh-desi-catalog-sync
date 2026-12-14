import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Link, useRouterState } from "@tanstack/react-router";
import {
  Activity,
  Boxes,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FileClock,
  LayoutDashboard,
  Leaf,
  Menu,
  Settings2,
  ShieldCheck,
  Tags,
  Wifi,
  WifiOff,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { type BackendHealth, DEFAULT_API_BASE_URL, fetchBackendHealth } from "@/lib/api";
import { cn } from "@/lib/utils";

type OperationsContextValue = {
  editMode: boolean;
  setEditMode: (enabled: boolean) => void;
  apiBaseUrl: string;
  connected: boolean;
  health: BackendHealth | null;
};

const OperationsContext = createContext<OperationsContextValue | null>(null);

export function useOperations() {
  const value = useContext(OperationsContext);
  if (!value) throw new Error("useOperations must be used inside the operations shell");
  return value;
}

const activeModules = [
  { title: "Inventory Explorer", path: "/inventory", icon: Boxes },
  { title: "Inventory Update", path: "/inventory-update", icon: Activity },
] as const;

const upcomingModules = [
  { title: "Data Hygiene & Audits", path: "/audits", icon: ShieldCheck },
  { title: "SKU Onboarding", path: "/onboarding", icon: Tags },
  { title: "Margin Analytics", path: "/analytics", icon: LayoutDashboard },
  { title: "Sync History", path: "/history", icon: FileClock },
] as const;

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = useRouterState({ select: (router) => router.location.pathname });
  const [collapsed, setCollapsed] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [apiBaseUrl, setApiBaseUrl] = useState(DEFAULT_API_BASE_URL);
  const [draftUrl, setDraftUrl] = useState(DEFAULT_API_BASE_URL);
  const [connected, setConnected] = useState(false);
  const [health, setHealth] = useState<BackendHealth | null>(null);
  const [checking, setChecking] = useState(false);
  const [connectionMessage, setConnectionMessage] = useState("");

  useEffect(() => {
    const saved = window.localStorage.getItem("sudh-desi-api-base-url");
    if (saved) {
      setApiBaseUrl(saved);
      setDraftUrl(saved);
    }
  }, []);

  useEffect(() => {
    let active = true;
    setChecking(true);
    fetchBackendHealth(apiBaseUrl).then((info) => {
      if (active) {
        setHealth(info);
        setConnected(info !== null);
        setChecking(false);
      }
    });
    return () => {
      active = false;
    };
  }, [apiBaseUrl]);

  const testConnection = async (save: boolean) => {
    setChecking(true);
    const candidate = draftUrl.trim().replace(/\/$/, "") || DEFAULT_API_BASE_URL;
    const info = await fetchBackendHealth(candidate);
    const status = info !== null;
    if (save) {
      window.localStorage.setItem("sudh-desi-api-base-url", candidate);
      setApiBaseUrl(candidate);
    }
    setHealth(info);
    setConnected(status);
    setChecking(false);
    setConnectionMessage(
      status
        ? "Backend responded successfully."
        : "Could not reach this URL; demo data remains available.",
    );
  };

  const currentTitle =
    [...activeModules, ...upcomingModules].find((item) => item.path === pathname)?.title ??
    "Inventory Explorer";
  const contextValue = { editMode, setEditMode, apiBaseUrl, connected, health };

  return (
    <OperationsContext.Provider value={contextValue}>
      <div className="min-h-screen bg-background text-foreground">
        <aside
          className={cn(
            "fixed inset-y-0 left-0 z-30 flex flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width] duration-200",
            collapsed ? "w-[76px]" : "w-[276px]",
          )}
        >
          <div
            className={cn(
              "flex h-[84px] items-center border-b border-sidebar-border",
              collapsed ? "justify-center px-2" : "gap-3 px-6",
            )}
          >
            <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-sidebar-accent text-sidebar-primary-foreground">
              <Leaf className="size-5" />
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <p className="truncate text-[17px] font-semibold tracking-tight">sudh desi</p>
                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-sidebar-foreground/60">
                  Operations hub
                </p>
              </div>
            )}
          </div>

          <div className="flex-1 overflow-y-auto px-3 py-6">
            <p
              className={cn(
                "mb-2 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-sidebar-foreground/45",
                collapsed && "sr-only",
              )}
            >
              Workspace
            </p>
            <nav aria-label="Active modules" className="space-y-1">
              {activeModules.map((item) => {
                const active =
                  pathname === item.path || (item.path === "/inventory" && pathname === "/");
                return (
                  <Link
                    key={item.path}
                    to={item.path}
                    aria-current={active ? "page" : undefined}
                    title={collapsed ? item.title : undefined}
                    className={cn(
                      "group flex min-h-11 items-center gap-3 rounded-xl px-3 text-[13px] font-medium transition-colors",
                      active
                        ? "bg-sidebar-accent text-sidebar-primary-foreground shadow-sm"
                        : "text-sidebar-foreground/75 hover:bg-sidebar-accent/70 hover:text-sidebar-foreground",
                      collapsed && "justify-center px-0",
                    )}
                  >
                    <item.icon className="size-[17px] shrink-0" />
                    {!collapsed && <span className="min-w-0 truncate">{item.title}</span>}
                    {active && !collapsed && (
                      <span className="ml-auto size-1.5 rounded-full bg-primary-foreground" />
                    )}
                  </Link>
                );
              })}
            </nav>

            <p
              className={cn(
                "mb-2 mt-8 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-sidebar-foreground/45",
                collapsed && "sr-only",
              )}
            >
              Coming next
            </p>
            <nav aria-label="Upcoming modules" className="space-y-1">
              {upcomingModules.map((item) => {
                const active = pathname === item.path;
                return (
                  <Link
                    key={item.path}
                    to={item.path}
                    aria-current={active ? "page" : undefined}
                    title={collapsed ? `${item.title} · Planned` : undefined}
                    className={cn(
                      "group flex min-h-11 items-center gap-3 rounded-xl px-3 text-[13px] font-medium transition-colors",
                      active
                        ? "bg-sidebar-accent text-sidebar-primary-foreground"
                        : "text-sidebar-foreground/65 hover:bg-sidebar-accent/70 hover:text-sidebar-foreground",
                      collapsed && "justify-center px-0",
                    )}
                  >
                    <item.icon className="size-[17px] shrink-0" />
                    {!collapsed && (
                      <>
                        <span className="min-w-0 flex-1 truncate">{item.title}</span>
                        <span className="rounded-full border border-sidebar-foreground/15 px-1.5 py-0.5 text-[9px] font-semibold text-sidebar-foreground/50">
                          Planned
                        </span>
                      </>
                    )}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="border-t border-sidebar-border p-3">
            <div
              className={cn(
                "rounded-2xl border border-sidebar-foreground/10 bg-sidebar-accent/35 p-3",
                collapsed && "flex justify-center p-2",
              )}
            >
              <div className={cn("flex items-center gap-2", collapsed && "justify-center")}>
                <span
                  className={cn(
                    "relative flex size-2 shrink-0",
                    connected ? "text-emerald-300" : "text-amber-300",
                  )}
                >
                  <span
                    className={cn(
                      "absolute inline-flex size-full animate-ping rounded-full opacity-40",
                      connected ? "bg-emerald-300" : "bg-amber-300",
                    )}
                  />
                  <span
                    className={cn(
                      "relative inline-flex size-2 rounded-full",
                      connected ? "bg-emerald-300" : "bg-amber-300",
                    )}
                  />
                </span>
                {!collapsed && (
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[11px] font-semibold">
                      {checking
                        ? "Checking connection"
                        : connected
                          ? "Live Backend Connected"
                          : "Demo Preview Mode"}
                    </p>
                    <p className="mt-0.5 truncate text-[9px] text-sidebar-foreground/55">
                      {apiBaseUrl}
                    </p>
                  </div>
                )}
                {!collapsed && (
                  <Settings2 className="size-3.5 shrink-0 text-sidebar-foreground/50" />
                )}
              </div>
              {!collapsed && (
                <div className="mt-3 border-t border-sidebar-foreground/10 pt-2.5">
                  <details className="group relative">
                    <summary className="flex cursor-pointer list-none items-center justify-between text-[10px] font-medium text-sidebar-foreground/70 hover:text-sidebar-foreground">
                      <span className="flex items-center gap-2">
                        <Settings2 className="size-3" /> Connection settings
                      </span>
                      <ChevronDown className="size-3 transition-transform group-open:rotate-180" />
                    </summary>
                    <div className="absolute bottom-7 left-0 z-40 w-[250px] rounded-xl border border-border bg-popover p-3 text-popover-foreground shadow-xl">
                      <label htmlFor="api-base-url" className="text-[11px] font-semibold">
                        FastAPI backend URL
                      </label>
                      <input
                        id="api-base-url"
                        value={draftUrl}
                        onChange={(event) => setDraftUrl(event.target.value)}
                        className="mt-2 h-9 w-full rounded-md border border-input bg-background px-2 text-xs outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
                        placeholder="http://localhost:8000"
                      />
                      <div className="mt-2 flex gap-2">
                        <Button
                          size="sm"
                          className="h-8 flex-1 text-[11px]"
                          onClick={() => void testConnection(true)}
                        >
                          {checking ? "Testing…" : "Save & test"}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-8 text-[11px]"
                          onClick={() => void testConnection(false)}
                        >
                          Test
                        </Button>
                      </div>
                      {connectionMessage && (
                        <p className="mt-2 text-[10px] text-muted-foreground">
                          {connectionMessage}
                        </p>
                      )}
                    </div>
                  </details>
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={() => setCollapsed((value) => !value)}
              className={cn(
                "mt-3 flex h-9 w-full items-center justify-center gap-2 rounded-xl text-sidebar-foreground/55 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground",
                !collapsed && "justify-start px-3",
              )}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              {collapsed ? (
                <ChevronRight className="size-4" />
              ) : (
                <>
                  <ChevronLeft className="size-4" />
                  <span className="text-[11px]">Collapse navigation</span>
                </>
              )}
            </button>
          </div>
        </aside>

        <div
          className={cn(
            "min-h-screen transition-[margin] duration-200",
            collapsed ? "ml-[76px]" : "ml-[276px]",
          )}
        >
          <header className="sticky top-0 z-20 flex h-[68px] items-center justify-between border-b border-border/80 bg-background/90 px-7 backdrop-blur-md">
            <div className="flex min-w-0 items-center gap-3">
              <div className="text-muted-foreground">
                <Menu className="size-4" />
              </div>
              <div className="flex min-w-0 items-center gap-2 text-xs">
                <span className="text-muted-foreground">Operations</span>
                <span className="text-border">/</span>
                <span className="truncate font-semibold text-foreground">{currentTitle}</span>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <div
                className={cn(
                  "hidden items-center gap-2 rounded-full border px-3 py-1.5 text-[11px] font-medium sm:flex",
                  connected
                    ? "border-primary/20 bg-primary/5 text-primary"
                    : "border-warning/25 bg-warning/10 text-warning-foreground",
                )}
              >
                <span
                  className={cn("size-1.5 rounded-full", connected ? "bg-primary" : "bg-warning")}
                />
                {connected ? (
                  <>
                    <Wifi className="size-3" />
                    Live connection
                  </>
                ) : (
                  <>
                    <WifiOff className="size-3" />
                    Demo data
                  </>
                )}
              </div>
              <div className="flex size-8 items-center justify-center rounded-full bg-primary/10 text-primary">
                <span className="text-[10px] font-bold">SD</span>
              </div>
            </div>
          </header>
          <main className="mx-auto w-full max-w-[1640px] px-6 py-7 xl:px-9">{children}</main>
        </div>
      </div>
    </OperationsContext.Provider>
  );
}
