import { render, screen } from "@testing-library/react";
import { CompletenessMeter } from "./completeness";

vi.mock("../state/AppContext", () => ({ useApp: () => ({ propertyById: {} }) }));

const base = { counts: { known: 2, correlated: 1, estimated: 0, unreliable: 0, missing: 3 }, profile: "diesel" };

describe("CompletenessMeter", () => {
  it("shows the score, a text status and what is missing", () => {
    render(<CompletenessMeter summary={{ ...base, score: 50, ready: false, missing_required: ["flash_point"], estimated_required: [] }} />);
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getByText("incomplete")).toBeInTheDocument();
    expect(screen.getByText("3 missing")).toBeInTheDocument();
    expect(screen.getByRole("meter").parentElement).toHaveAttribute("title", expect.stringMatching(/missing: flash point/));
  });
  it("distinguishes data from estimates", () => {
    const { rerender } = render(<CompletenessMeter compact summary={{ ...base, score: 100, ready: true, missing_required: [], estimated_required: ["density"] }} />);
    expect(screen.getByText("ready (estimates)")).toBeInTheDocument();
    rerender(<CompletenessMeter compact summary={{ ...base, score: 100, ready: true, missing_required: [], estimated_required: [] }} />);
    expect(screen.getByText("ready")).toBeInTheDocument();
  });
});
