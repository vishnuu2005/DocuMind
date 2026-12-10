import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { RoleGate } from "@/components/auth/role-gate";
import { useAuthStore } from "@/stores/auth-store";

describe("RoleGate", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
  });

  it("renders fallback when user is unauthenticated", () => {
    render(
      <RoleGate allowedOrgRoles={["owner"]} fallback={<span>Denied</span>}>
        <span>Allowed</span>
      </RoleGate>,
    );
    expect(screen.getByText("Denied")).toBeInTheDocument();
    expect(screen.queryByText("Allowed")).not.toBeInTheDocument();
  });

  it("renders fallback when user role is not in allowedOrgRoles", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "m@acme.com",
      full_name: "Member",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "member" },
    });
    render(
      <RoleGate allowedOrgRoles={["owner", "admin"]} fallback={<span>Forbidden</span>}>
        <span>Admin Only</span>
      </RoleGate>,
    );
    expect(screen.getByText("Forbidden")).toBeInTheDocument();
    expect(screen.queryByText("Admin Only")).not.toBeInTheDocument();
  });

  it("renders children when user role is authorized", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "a@acme.com",
      full_name: "Admin",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "admin" },
    });
    render(
      <RoleGate allowedOrgRoles={["owner", "admin"]}>
        <span>Admin Panel</span>
      </RoleGate>,
    );
    expect(screen.getByText("Admin Panel")).toBeInTheDocument();
  });
});
