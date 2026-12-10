import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProfileSettingsPage from "@/app/(dashboard)/settings/profile/page";
import { useAuthStore } from "@/stores/auth-store";

describe("ProfileSettingsPage", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("syncs fullName when user session hydrates after initial render", async () => {
    render(<ProfileSettingsPage />);
    expect(screen.getByLabelText("Full Name")).toHaveValue("");

    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "hydrated@acme.com",
      full_name: "Hydrated User",
      is_active: true,
      active_organization: null,
    });

    await waitFor(() => {
      expect(screen.getByLabelText("Full Name")).toHaveValue("Hydrated User");
    });
  });

  it("submits profile update and shows confirmation", async () => {
    const user = userEvent.setup();
    useAuthStore.getState().setSession("tok", {
      id: "u1",
      email: "user@acme.com",
      full_name: "Old Name",
      is_active: true,
      active_organization: null,
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            id: "u1",
            email: "user@acme.com",
            full_name: "New Name",
            is_active: true,
            active_organization: null,
          }),
          { status: 200 },
        ),
      ),
    );

    render(<ProfileSettingsPage />);
    const input = screen.getByLabelText("Full Name");
    await user.clear(input);
    await user.type(input, "New Name");
    await user.click(screen.getByRole("button", { name: "Save Changes" }));

    expect(await screen.findByText("Profile updated.")).toBeInTheDocument();
  });
});
