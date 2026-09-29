import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { Card, Collapsible, ConfidenceBadge, EmptyState, ErrorBoundary, Field, IssueList, JsonView, ResultStatusBadge,
  SpecBadge, Spinner, Stat, Tabs } from "./ui";

describe("status badges", () => {
  it("always carry an icon and a text label (never colour alone)", () => {
    const { container } = render(<><ConfidenceBadge value="low" /><SpecBadge value="fail" /><ResultStatusBadge value="not_blendable" /></>);
    expect(screen.getByText("low")).toBeInTheDocument();
    expect(screen.getByText("fail")).toBeInTheDocument();
    expect(screen.getByText("not blendable")).toBeInTheDocument();
    const icons = container.querySelectorAll(".badge-icon");
    expect(icons).toHaveLength(3);
    icons.forEach((i) => expect(i.textContent).not.toBe(""));
    expect(container.querySelector(".badge-serious")).not.toBeNull();
    expect(container.querySelector(".badge-critical")).not.toBeNull();
  });
});

describe("IssueList", () => {
  it("orders issues by severity and shows codes", () => {
    render(<IssueList issues={[
      { severity: "info", code: "A.INFO", message: "note" },
      { severity: "critical", code: "B.CRIT", message: "unsafe" },
      { severity: "warning", code: "C.WARN", message: "check" },
    ]} />);
    const items = screen.getAllByRole("listitem").map((li) => li.querySelector("code")?.textContent);
    expect(items).toEqual(["B.CRIT", "C.WARN", "A.INFO"]);
  });
  it("states explicitly when there is nothing to report", () => {
    render(<IssueList issues={[]} empty="All balanced." />);
    expect(screen.getByText("All balanced.")).toBeInTheDocument();
  });
});

describe("layout primitives", () => {
  it("render titles, labels and hints", () => {
    render(<Card title="Recipe" actions={<button type="button">Run</button>}>
      <Field label="Blend name" hint="shown in reports"><input /></Field>
      <Stat label="Receipts" value="400900" hint="kg/h" /><EmptyState title="Nothing yet">Run a blend</EmptyState>
      <JsonView data={{ a: 1 }} /><Spinner /></Card>);
    expect(screen.getByRole("heading", { name: "Recipe" })).toBeInTheDocument();
    expect(screen.getByLabelText(/Blend name/)).toBeInTheDocument();
    expect(screen.getByText("shown in reports")).toBeInTheDocument();
    expect(screen.getByText("400900")).toBeInTheDocument();
    expect(screen.getByText("Run a blend")).toBeInTheDocument();
    expect(screen.getByText(/"a": 1/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Working…");
  });
  it("tabs expose selection state and switch", () => {
    function T() {
      const [v, setV] = useState<"a" | "b">("a");
      return <Tabs tabs={[{ id: "a", label: "Properties" }, { id: "b", label: "Issues" }]} value={v} onChange={setV} />;
    }
    render(<T />);
    fireEvent.click(screen.getByRole("tab", { name: "Issues" }));
    expect(screen.getByRole("tab", { name: "Issues" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Properties" })).toHaveAttribute("aria-selected", "false");
  });
  it("collapsible toggles its body", () => {
    render(<Collapsible title="Options">body</Collapsible>);
    expect(screen.queryByText("body")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Options/ }));
    expect(screen.getByText("body")).toBeInTheDocument();
  });
  it("error boundary contains a crashing view and can retry", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    let crash = true;
    function Boom() {
      if (crash) throw new Error("kaboom");
      return <p>recovered</p>;
    }
    render(<ErrorBoundary><Boom /></ErrorBoundary>);
    expect(screen.getByRole("alert")).toHaveTextContent("kaboom");
    crash = false;
    fireEvent.click(screen.getByText("Try again"));
    expect(screen.getByText("recovered")).toBeInTheDocument();
    spy.mockRestore();
  });
});
