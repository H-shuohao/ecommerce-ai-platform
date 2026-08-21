import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EmptyState, ErrorState } from "./PageState";

describe("page states", () => {
  it("explains an empty state with a next step", () => {
    render(<EmptyState title="暂无任务" description="提交任务后会显示在这里。" />);
    expect(screen.getByText("提交任务后会显示在这里。")).toBeInTheDocument();
  });

  it("offers a retry action after a read failure", () => {
    const retry = vi.fn();
    render(<ErrorState error={new Error("读取失败")} retry={retry} />);
    fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
    expect(retry).toHaveBeenCalledOnce();
  });
});
