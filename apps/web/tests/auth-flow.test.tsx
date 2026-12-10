import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/(auth)/login/page";
import { apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

describe("Frontend Auth & API Client", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("retries once on 401 using single-flight refresh", async () => {
    useAuthStore.getState().setSession("expired-token", {
      id: "u1",
      email: "a@b.com",
      full_name: "A B",
      is_active: true,
      active_organization: { id: "org1", name: "Acme", slug: "acme", org_role: "owner" },
    });
    document.cookie = "documind_csrf=csrf-123";

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "EXPIRED", message: "Expired", request_id: "r1" } }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "fresh-token",
            token_type: "bearer",
            expires_in: 900,
            user: {
              id: "u1",
              email: "a@b.com",
              full_name: "A B",
              is_active: true,
              active_organization: { id: "org1", name: "Acme", slug: "acme", org_role: "owner" },
            },
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: "org1", name: "Acme" }), { status: 200 }));

    vi.stubGlobal("fetch", fetchMock);

    const data = await apiFetch<{ id: string; name: string }>("/organizations/current");
    expect(data.name).toBe("Acme");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(useAuthStore.getState().accessToken).toBe("fresh-token");
  });

  it("validates login form before submission", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);
    const emailInput = screen.getByLabelText("Work Email");
    const passwordInput = screen.getByLabelText("Password");
    expect(emailInput).toHaveAttribute("autocomplete", "email");
    expect(passwordInput).toHaveAttribute("autocomplete", "current-password");
    await user.type(emailInput, "user@acme.com");
    await user.type(passwordInput, "ValidPassword!123");
    expect(screen.getByRole("button", { name: "Sign In" })).toBeEnabled();
  });

  it("omits Content-Type header for FormData bodies", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    const form = new FormData();
    form.append("file", new Blob(["hello"], { type: "text/plain" }), "hello.txt");
    await apiFetch<{ ok: boolean }>("/documents", { method: "POST", body: form });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const sentHeaders = new Headers(init.headers);
    expect(sentHeaders.has("Content-Type")).toBe(false);
  });
});
