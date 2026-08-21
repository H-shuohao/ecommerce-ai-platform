import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("translates a warning state into an operator-facing label", () => {
    render(<StatusBadge state="warning" />);
    expect(screen.getByText("需留意")).toBeInTheDocument();
  });
});
