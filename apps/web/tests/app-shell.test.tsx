import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RoleGate } from "@/components/auth/role-gate";
import { AppShell } from "@/components/layout/app-shell";
import { useAuthStore } from "@/stores/auth-store";
import { useWorkspaceStore } from "@/stores/workspace-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

describe("AppShell, WorkspaceSwitcher & RoleGate", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    useWorkspaceStore.getState().setActiveWorkspace(null);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify([
            {
              id: "ws-1",
              organization_id: "org-1",
              name: "Engineering",
              slug: "engineering",
              description: null,
              is_archived: false,
              require_approval: true,
              perm_epoch: 1,
              manifest_epoch: 1,
            },
          ]),
          { status: 200 },
        ),
      ),
    );
  });

  it("hides admin links for regular members via RoleGate", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "member@acme.com",
      full_name: "Member User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "member" },
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Main Body</div>
        </AppShell>
      </QueryClientProvider>,
    );

    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(screen.queryByText("Organization Settings")).not.toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Primary navigation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dashboard" })).toHaveAttribute("aria-current", "page");
  });

  it("renders protected content for owners via RoleGate", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    render(
      <RoleGate allowedOrgRoles={["owner", "admin"]}>
        <span>Admin Action</span>
      </RoleGate>,
    );
    expect(screen.getByText("Admin Action")).toBeInTheDocument();
  });

  it("clears auth, workspace store, and query cache on sign out", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });
    useWorkspaceStore.getState().setActiveWorkspace({
      id: "ws-1",
      organization_id: "org-1",
      name: "Engineering",
      slug: "engineering",
      description: null,
      is_archived: false,
      require_approval: true,
      perm_epoch: 1,
      manifest_epoch: 1,
    });

    const qc = new QueryClient();
    qc.setQueryData(["workspaces", "org-1"], [{ id: "ws-1" }]);
    render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Body</div>
        </AppShell>
      </QueryClientProvider>,
    );

    await user.click(screen.getByRole("button", { name: /sign out/i }));
    await waitFor(() => {
      expect(useAuthStore.getState().accessToken).toBeNull();
      expect(useWorkspaceStore.getState().activeWorkspace).toBeNull();
      expect(qc.getQueryData(["workspaces", "org-1"])).toBeUndefined();
    });
  });

  it("replaces stale activeWorkspace when organization workspaces load", async () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });
    useWorkspaceStore.getState().setActiveWorkspace({
      id: "ws-stale-from-other-org",
      organization_id: "org-old",
      name: "Old Org WS",
      slug: "old-org-ws",
      description: null,
      is_archived: false,
      require_approval: true,
      perm_epoch: 1,
      manifest_epoch: 1,
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Main Body</div>
        </AppShell>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(useWorkspaceStore.getState().activeWorkspace?.id).toBe("ws-1");
    });
  });

  it("toggles sidebar collapsed state via toggle button", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Main Body</div>
        </AppShell>
      </QueryClientProvider>,
    );

    const toggle = screen.getByRole("button", { name: "Collapse sidebar" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(true);
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("disables workspace selector when no workspaces exist", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify([]), { status: 200 })));
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AppShell>
          <div>Main Body</div>
        </AppShell>
      </QueryClientProvider>,
    );
    expect(screen.getByLabelText("Active workspace")).toBeDisabled();
  });
});
