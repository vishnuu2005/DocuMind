import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RegisterPage from "@/app/(auth)/register/page";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

describe("RegisterPage", () => {
  beforeEach(() => {
    useAuthStore.getState().clearSession();
    vi.restoreAllMocks();
  });

  it("exposes autocomplete and links validation error via aria-describedby", async () => {
    const user = userEvent.setup();
    render(<RegisterPage />);

    expect(screen.getByLabelText("Full Name")).toHaveAttribute("autocomplete", "name");
    expect(screen.getByLabelText("Organization Name")).toHaveAttribute("autocomplete", "organization");
    expect(screen.getByLabelText("Work Email")).toHaveAttribute("autocomplete", "email");
    expect(screen.getByLabelText("Password (min 10 chars)")).toHaveAttribute(
      "autocomplete",
      "new-password",
    );

    await user.type(screen.getByLabelText("Full Name"), "A");
    await user.type(screen.getByLabelText("Organization Name"), "Acme");
    await user.type(screen.getByLabelText("Work Email"), "a@acme.com");
    await user.type(screen.getByLabelText("Password (min 10 chars)"), "short");
    await user.click(screen.getByRole("button", { name: "Create Organization" }));

    expect(screen.getByLabelText("Full Name")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Full Name")).toHaveAttribute(
      "aria-describedby",
      "register-error",
    );
  });
});
