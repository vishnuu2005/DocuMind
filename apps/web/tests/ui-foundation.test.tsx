import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import HomePage from "@/app/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";

describe("UI Foundation", () => {
  it("renders landing links and base primitives", () => {
    render(<HomePage />);
    expect(screen.getByText("DocuMind Enterprise Knowledge Platform")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign In" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Create Organization" })).toHaveAttribute("href", "/register");
  });

  it("renders Button and Badge variants", () => {
    render(
      <div>
        <Button variant="outline">Save</Button>
        <Button loading>Saving</Button>
        <Badge variant="success">Published</Badge>
        <Badge variant="outline">Draft</Badge>
      </div>,
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    const loadingBtn = screen.getByRole("button", { name: "Saving" });
    expect(loadingBtn).toBeDisabled();
    expect(loadingBtn).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Published")).toBeInTheDocument();
    expect(screen.getByText("Draft")).toHaveClass("border-slate-300");
  });

  it("sets appropriate ARIA role and live politeness per Alert variant", () => {
    render(
      <div>
        <Alert variant="destructive">Error occurred</Alert>
        <Alert variant="success">Saved successfully</Alert>
      </div>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Error occurred");
    expect(screen.getByRole("status")).toHaveTextContent("Saved successfully");
  });

  it("renders Card with CardFooter", () => {
    render(
      <Card>
        <CardHeader>
          <CardTitle>Title</CardTitle>
        </CardHeader>
        <CardContent>Body</CardContent>
        <CardFooter>Footer Actions</CardFooter>
      </Card>,
    );
    expect(screen.getByText("Footer Actions")).toBeInTheDocument();
  });

  it("applies error styling and aria-invalid when Input error prop is true", () => {
    render(<Input aria-label="Email" error />);
    const input = screen.getByLabelText("Email");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.className).toContain("border-red-500");
  });
});
