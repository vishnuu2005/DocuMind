import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";

describe("apiFetch edge cases", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    document.cookie = "documind_csrf=csrf-token-xyz";
    vi.restoreAllMocks();
  });

  it("returns undefined on 204 No Content", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 204 })));
    const result = await apiFetch<void>("/workspaces/ws-1", { method: "DELETE" });
    expect(result).toBeUndefined();
  });

  it("parses DocuMind API error envelopes into ApiClientError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: "ROLE_IN_USE",
              message: "Role is still assigned.",
              request_id: "req_1",
            },
          }),
          { status: 409 },
        ),
      ),
    );

    await expect(apiFetch("/roles/r1", { method: "DELETE" })).rejects.toMatchObject({
      name: "Error",
      status: 409,
      code: "ROLE_IN_USE",
      message: "Role is still assigned.",
    });
  });

  it("injects X-CSRF-Token on mutations and omits it on GET", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([]), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/workspaces");
    await apiFetch("/workspaces", { method: "POST", body: JSON.stringify({ name: "Legal" }) });

    const getHeaders = new Headers((fetchMock.mock.calls[0] as [string, RequestInit])[1].headers);
    const postHeaders = new Headers((fetchMock.mock.calls[1] as [string, RequestInit])[1].headers);

    expect(getHeaders.has("X-CSRF-Token")).toBe(false);
    expect(postHeaders.get("X-CSRF-Token")).toBe("csrf-token-xyz");
  });

  it("clears auth session when 401 refresh fails", async () => {
    useAuthStore.getState().setSession("stale-tok", {
      id: "u1",
      email: "a@b.com",
      full_name: "A B",
      is_active: true,
      active_organization: { id: "org-1", name: "Acme", slug: "acme", org_role: "owner" },
    });

    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(null, { status: 401 }))
        .mockResolvedValueOnce(new Response(null, { status: 401 })),
    );

    await expect(apiFetch("/organizations/current")).rejects.toBeInstanceOf(ApiClientError);
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useAuthStore.getState().user).toBeNull();
  });
});
