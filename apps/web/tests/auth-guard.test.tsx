import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthGuard } from "@/components/auth/auth-guard";
import { useAuthStore } from "@/stores/auth-store";

const replaceMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock }),
}));

describe("AuthGuard", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    replaceMock.mockReset();
    vi.restoreAllMocks();
  });

  it("hydrates session via /auth/refresh when accessToken is absent", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "hydrated-token",
            token_type: "bearer",
            expires_in: 900,
            user: {
              id: "u1",
              email: "user@acme.com",
              full_name: "Hydrated User",
              is_active: true,
              active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
            },
          }),
          { status: 200 },
        ),
      ),
    );

    render(
      <AuthGuard>
        <div>Protected Content</div>
      </AuthGuard>,
    );

    expect(await screen.findByText("Protected Content")).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBe("hydrated-token");
  });

  it("redirects to /login when silent refresh fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 401 })));

    render(
      <AuthGuard>
        <div>Protected Content</div>
      </AuthGuard>,
    );

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
  });
});
