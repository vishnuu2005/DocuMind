"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  LayoutDashboard,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  UserCircle,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { RoleGate } from "@/components/auth/role-gate";
import { WorkspaceSwitcher } from "@/components/layout/workspace-switcher";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api-client";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import { useWorkspaceStore } from "@/stores/workspace-store";

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const user = useAuthStore((s) => s.user);
  const clearSession = useAuthStore((s) => s.clearSession);
  const sidebarCollapsed = useWorkspaceStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useWorkspaceStore((s) => s.toggleSidebar);

  async function handleLogout() {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // Clear local session regardless
    } finally {
      clearSession();
      useWorkspaceStore.getState().setActiveWorkspace(null);
      queryClient.clear();
      router.push("/login");
    }
  }

  const navItems = [
    { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    { href: "/settings/profile", label: "Profile", icon: UserCircle },
  ];

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside
        className={cn(
          "flex flex-col border-r border-slate-200 bg-white p-4 transition-all",
          sidebarCollapsed ? "w-20" : "w-64",
        )}
      >
        <div className="mb-6 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-6 w-6 shrink-0 text-blue-700" aria-hidden="true" />
            {!sidebarCollapsed && (
              <span className="text-lg font-bold tracking-tight text-slate-900">DocuMind</span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            {!sidebarCollapsed && <Badge variant="secondary">M1</Badge>}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={toggleSidebar}
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!sidebarCollapsed}
              className="h-8 w-8 p-0"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
              ) : (
                <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
              )}
            </Button>
          </div>
        </div>

        <div className="mb-4 rounded-md border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
            <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Organization</span>
          </div>
          <p className="mt-1 truncate text-sm font-semibold text-slate-900">
            {user?.active_organization?.name ?? "No Organization"}
          </p>
          <p className="text-xs text-slate-500">Role: {user?.active_organization?.org_role ?? "—"}</p>
        </div>

        <div className="mb-6">
          <WorkspaceSwitcher />
        </div>

        <nav aria-label="Primary navigation" className="flex-1 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                  active
                    ? "bg-blue-50 text-blue-700"
                    : "text-slate-700 hover:bg-slate-100 hover:text-slate-900",
                )}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                {item.label}
              </Link>
            );
          })}

          <RoleGate allowedOrgRoles={["owner", "admin"]}>
            <Link
              href="/settings/organization"
              aria-current={pathname === "/settings/organization" ? "page" : undefined}
              className={cn(
                "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                pathname === "/settings/organization"
                  ? "bg-blue-50 text-blue-700"
                  : "text-slate-700 hover:bg-slate-100 hover:text-slate-900",
              )}
            >
              <Settings className="h-4 w-4" aria-hidden="true" />
              Organization Settings
            </Link>
          </RoleGate>
        </nav>

        <div className="border-t border-slate-200 pt-4">
          <p className="truncate text-xs font-medium text-slate-700">{user?.full_name ?? "Guest"}</p>
          <p className="mb-3 truncate text-xs text-slate-500">{user?.email ?? ""}</p>
          <Button variant="outline" size="sm" className="w-full" onClick={handleLogout}>
            <LogOut className="mr-2 h-3.5 w-3.5" aria-hidden="true" />
            Sign Out
          </Button>
        </div>
      </aside>

      <main className="flex-1 p-8">{children}</main>
    </div>
  );
}
