import { describe, expect, it } from "vitest";
import { cn } from "@/lib/utils";

describe("cn utility", () => {
  it("merges conditional class names and filters falsy values", () => {
    expect(cn("px-2", false && "hidden", undefined, null, "text-sm")).toBe("px-2 text-sm");
  });

  it("resolves conflicting Tailwind utility classes in favor of the latest class", () => {
    expect(cn("px-2 py-1 text-slate-600", "px-4 text-blue-700")).toBe(
      "py-1 px-4 text-blue-700",
    );
  });
});
