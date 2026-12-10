import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "@/app/(dashboard)/dashboard/page";
import { useAuthStore } from "@/stores/auth-store";
import { useWorkspaceStore } from "@/stores/workspace-store";

describe("DashboardPage", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    useWorkspaceStore.getState().setActiveWorkspace(null);
    vi.restoreAllMocks();
  });

  it("shows accessible validation error when workspace name is under 2 characters", async () => {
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
        <DashboardPage />
      </QueryClientProvider>,
    );

    const input = screen.getByLabelText("Workspace Name");
    await user.type(input, "A");
    await user.click(screen.getByRole("button", { name: "Create Workspace" }));

    expect(screen.getByText("Workspace name must be at least 2 characters.")).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAttribute("aria-describedby", "ws-name-error");
  });
});
