import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrganizationSettingsPage from "@/app/(dashboard)/settings/organization/page";
import { useAuthStore } from "@/stores/auth-store";

describe("OrganizationSettingsPage", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("renders invite role select with focus-visible ring for admins", async () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify([]), { status: 200 })),
    );

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    const select = screen.getByLabelText("Role");
    expect(select.className).toContain("focus-visible:ring-2");
    expect(select.className).toContain("focus-visible:ring-blue-600");
  });

  it("displays error alerts when member and invitation queries fail", async () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ error: { code: "ERR", message: "Boom" } }), { status: 500 }),
      ),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Failed to load organization members.")).toBeInTheDocument();
    expect(await screen.findByText("Failed to load invitations.")).toBeInTheDocument();
  });
});
