import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AcceptInvitePage from "@/app/(auth)/accept-invite/page";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams("token=inv-tok-123"),
}));

describe("AcceptInvitePage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("pre-fills token from query param and submits invitation acceptance", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ status: "accepted" }), { status: 200 })),
    );

    render(<AcceptInvitePage />);
    expect(screen.getByLabelText("Invitation Token")).toHaveValue("inv-tok-123");

    await user.click(screen.getByRole("button", { name: "Accept Invitation" }));
    expect(await screen.findByText("Invitation accepted! Redirecting...")).toBeInTheDocument();
  });

  it("displays API error message when invitation acceptance fails", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: "INVITATION_EXPIRED", message: "Invitation has expired.", request_id: "r1" },
          }),
          { status: 410 },
        ),
      ),
    );

    render(<AcceptInvitePage />);
    await user.click(screen.getByRole("button", { name: "Accept Invitation" }));
    expect(await screen.findByText("Invitation has expired.")).toBeInTheDocument();
  });
});

describe("AcceptInvitePage auth prompt", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
  });

  it("prompts unauthenticated users to sign in or register", () => {
    render(<AcceptInvitePage />);
    expect(screen.getByRole("link", { name: "sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "create an account" })).toHaveAttribute(
      "href",
      "/register",
    );
  });

  it("hides sign-in prompt when authenticated", () => {
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "a@b.com",
      full_name: "A B",
      is_active: true,
      active_organization: null,
    });
    render(<AcceptInvitePage />);
    expect(screen.queryByRole("link", { name: "sign in" })).not.toBeInTheDocument();
  });
});
