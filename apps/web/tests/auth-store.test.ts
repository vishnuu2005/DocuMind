import { beforeEach, describe, expect, it } from "vitest";
import { useAuthStore } from "@/stores/auth-store";

describe("useAuthStore", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
  });

  it("updates activeOrganizationId and user.active_organization atomically", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "a@acme.com",
      full_name: "Alice",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    useAuthStore.getState().setActiveOrganization({
      id: "org-2",
      name: "Beta",
      slug: "beta",
      org_role: "member",
    });

    expect(useAuthStore.getState().activeOrganizationId).toBe("org-2");
    expect(useAuthStore.getState().user?.active_organization?.name).toBe("Beta");
    expect(useAuthStore.getState().user?.active_organization?.org_role).toBe("member");
  });
});
