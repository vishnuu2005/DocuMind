"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useWorkspaceStore } from "@/stores/workspace-store";
import type { WorkspaceOut } from "@/types/api";

export function WorkspaceSwitcher() {
  const orgId = useAuthStore((s) => s.activeOrganizationId);
  const accessToken = useAuthStore((s) => s.accessToken);
  const activeWorkspace = useWorkspaceStore((s) => s.activeWorkspace);
  const setActiveWorkspace = useWorkspaceStore((s) => s.setActiveWorkspace);

  const { data: workspaces = [], isLoading, isError } = useQuery({
    queryKey: ["workspaces", orgId],
    queryFn: () => apiFetch<WorkspaceOut[]>("/workspaces"),
    enabled: Boolean(orgId && accessToken),
  });

  useEffect(() => {
    if (isLoading) return;
    if (workspaces.length === 0) {
      if (activeWorkspace !== null) {
        setActiveWorkspace(null);
      }
      return;
    }
    const belongsToOrg = activeWorkspace && workspaces.some((w) => w.id === activeWorkspace.id);
    if (!belongsToOrg) {
      setActiveWorkspace(workspaces[0]);
    }
  }, [activeWorkspace, isLoading, workspaces, setActiveWorkspace]);

  return (
    <div className="space-y-1">
      <label htmlFor="workspace-select" className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        Workspace
      </label>
      <select
        id="workspace-select"
        aria-label="Active workspace"
        aria-busy={isLoading}
        disabled={isLoading || workspaces.length === 0}
        value={activeWorkspace?.id ?? ""}
        onChange={(e) => {
          const next = workspaces.find((w) => w.id === e.target.value) ?? null;
          setActiveWorkspace(next);
        }}
        className="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-600 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {isError ? (
          <option value="">Failed to load workspaces</option>
        ) : isLoading ? (
          <option value="">Loading workspaces...</option>
        ) : workspaces.length === 0 ? (
          <option value="">No workspaces yet</option>
        ) : (
          workspaces.map((ws) => (
            <option key={ws.id} value={ws.id}>
              {ws.name}
            </option>
          ))
        )}
      </select>
    </div>
  );
}
