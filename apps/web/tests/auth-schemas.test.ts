import { describe, expect, it } from "vitest";
import { loginSchema, registerSchema } from "@/features/auth/schemas";

describe("auth schemas", () => {
  it("trims email, fullName, and organizationName", () => {
    const login = loginSchema.parse({ email: "  user@acme.com  ", password: "secret" });
    expect(login.email).toBe("user@acme.com");

    const reg = registerSchema.parse({
      fullName: "  Alice Smith  ",
      email: "  alice@acme.com  ",
      password: "StrongPassword!2026",
      organizationName: "  Acme Corp  ",
    });
    expect(reg.fullName).toBe("Alice Smith");
    expect(reg.email).toBe("alice@acme.com");
    expect(reg.organizationName).toBe("Acme Corp");
  });

  it("rejects whitespace-only passwords on registration", () => {
    const res = registerSchema.safeParse({
      fullName: "Alice",
      email: "alice@acme.com",
      password: "            ",
      organizationName: "Acme",
    });
    expect(res.success).toBe(false);
  });
});
