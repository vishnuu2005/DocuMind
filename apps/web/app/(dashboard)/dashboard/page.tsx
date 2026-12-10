"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { RoleGate } from "@/components/auth/role-gate";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Label } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { ApiClientError, apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import { useWorkspaceStore } from "@/stores/workspace-store";
import type { WorkspaceOut } from "@/types/api";

export default function DashboardPage() {
  const queryClient = useQueryClient();
  const orgId = useAuthStore((s) => s.activeOrganizationId);
  const activeWorkspace = useWorkspaceStore((s) => s.activeWorkspace);
  const setActiveWorkspace = useWorkspaceStore((s) => s.setActiveWorkspace);
  const [wsName, setWsName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const createWs = useMutation({
    mutationFn: (name: string) =>
      apiFetch<WorkspaceOut>("/workspaces", {
        method: "POST",
        body: JSON.stringify({ name, require_approval: true }),
      }),
    onSuccess: (created) => {
      setWsName("");
      setError(null);
      setActiveWorkspace(created);
      queryClient.invalidateQueries({ queryKey: ["workspaces", orgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiClientError ? err.message : "Failed to create workspace");
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Workspace Overview</h1>
        <p className="text-sm text-slate-600">
          Milestone 1 foundation ready: tenant isolation, RBAC, workspaces, and outbox/audit enabled.
        </p>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Active Workspace</CardTitle>
            <CardDescription>Current tenant-isolated knowledge boundary</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {activeWorkspace ? (
              <>
                <p>
                  <span className="font-medium">Name:</span> {activeWorkspace.name}
                </p>
                <p>
                  <span className="font-medium">Slug:</span> {activeWorkspace.slug}
                </p>
                <p>
                  <span className="font-medium">Permission Epoch:</span> {activeWorkspace.perm_epoch}
                </p>
                <p>
                  <span className="font-medium">Manifest Epoch:</span> {activeWorkspace.manifest_epoch}
                </p>
              </>
            ) : (
              <p className="text-slate-500">Select or create a workspace to begin.</p>
            )}
          </CardContent>
        </Card>

        <RoleGate allowedOrgRoles={["owner", "admin"]}>
          <Card>
            <CardHeader>
              <CardTitle>Create Workspace</CardTitle>
              <CardDescription>Isolate documents and permissions by department or project</CardDescription>
            </CardHeader>
            <CardContent>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const trimmed = wsName.trim();
                  if (trimmed.length < 2) {
                    setError("Workspace name must be at least 2 characters.");
                    return;
                  }
                  setError(null);
                  createWs.mutate(trimmed);
                }}
                className="space-y-3"
              >
                {error && (
                  <Alert id="ws-name-error" variant="destructive">
                    {error}
                  </Alert>
                )}
                <div className="space-y-1.5">
                  <Label htmlFor="ws-name">Workspace Name</Label>
                  <Input
                    id="ws-name"
                    value={wsName}
                    onChange={(e) => setWsName(e.target.value)}
                    placeholder="Legal & Compliance"
                    aria-invalid={Boolean(error)}
                    aria-describedby={error ? "ws-name-error" : undefined}
                    required
                  />
                </div>
                <Button type="submit" disabled={createWs.isPending}>
                  {createWs.isPending ? "Creating..." : "Create Workspace"}
                </Button>
              </form>
            </CardContent>
          </Card>
        </RoleGate>
      </div>
    </div>
  );
}
