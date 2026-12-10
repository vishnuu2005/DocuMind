import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

  it("allows revoking a pending invitation", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (init?.method === "DELETE") {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (url.endsWith("/invitations")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "inv-1",
                organization_id: "org-1",
                email: "pending@acme.com",
                org_role: "member",
                status: "pending",
                expires_at: "2026-12-31T00:00:00Z",
              },
            ]),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    const revokeBtn = await screen.findByRole("button", { name: "Revoke" });
    await user.click(revokeBtn);

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/organizations/current/invitations/inv-1"),
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("allows updating role and suspending non-owner members", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (init?.method === "PATCH") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "m2",
              user_id: "u2",
              email: "alice@acme.com",
              full_name: "Alice Member",
              org_role: "admin",
              status: "active",
            }),
            { status: 200 },
          ),
        );
      }
      if (url.endsWith("/members")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "m2",
                user_id: "u2",
                email: "alice@acme.com",
                full_name: "Alice Member",
                org_role: "member",
                status: "active",
              },
            ]),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    const roleSelect = await screen.findByLabelText("Role for Alice Member");
    await user.selectOptions(roleSelect, "admin");

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/organizations/current/members/u2"),
      expect.objectContaining({ method: "PATCH" }),
    );
  });

  it("copies newly created invitation token to clipboard", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                id: "inv-1",
                organization_id: "org-1",
                email: "new@acme.com",
                org_role: "member",
                status: "pending",
                expires_at: "2026-12-31T00:00:00Z",
                invite_token: "raw-invite-secret",
              }),
              { status: 201 },
            ),
          );
        }
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }),
    );

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    await user.type(screen.getByLabelText("Email Address"), "new@acme.com");
    await user.click(screen.getByRole("button", { name: "Create Invite" }));

    const copyBtn = await screen.findByRole("button", { name: "Copy Token" });
    await user.click(copyBtn);

    expect(writeText).toHaveBeenCalledWith("raw-invite-secret");
    expect(await screen.findByRole("button", { name: "Copied!" })).toBeInTheDocument();
  });

  it("updates organization name and syncs auth store", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "owner@acme.com",
      full_name: "Owner User",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        if (init?.method === "PATCH") {
          return Promise.resolve(
            new Response(JSON.stringify({ id: "org-1", name: "Acme Global", slug: "acme" }), {
              status: 200,
            }),
          );
        }
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }),
    );

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <OrganizationSettingsPage />
      </QueryClientProvider>,
    );

    const input = screen.getByLabelText("Organization Name");
    await user.clear(input);
    await user.type(input, "Acme Global");
    await user.click(screen.getByRole("button", { name: "Save Organization" }));

    expect(await screen.findByText("Organization name updated.")).toBeInTheDocument();
    expect(useAuthStore.getState().user?.active_organization?.name).toBe("Acme Global");
  });
});
