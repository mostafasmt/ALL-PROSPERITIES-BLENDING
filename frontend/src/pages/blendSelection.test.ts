import { linesFromSelection } from "./Blend";

vi.mock("../state/AppContext", () => ({ useApp: () => ({}) }));

describe("blend lines from a catalog selection", () => {
  it("splits evenly in wt% (safe for gas + liquid) and sums to exactly 100", () => {
    const items = ["kerosene_generic", "asphalt_50_70", "diesel_en590", "lpg_commercial", "hydrogen", "my_custom"]
      .map((id) => ({ id, name: id, category: "product", phase: id === "hydrogen" ? "gas" : "liquid" }));
    const lines = linesFromSelection(items, []);
    expect(lines.map((l) => l.catalog_id)).toEqual(items.map((x) => x.id));
    expect(lines.every((l) => l.unit === "wt%")).toBe(true);
    expect(lines.reduce((s, l) => s + l.amount, 0)).toBeCloseTo(100, 9);
  });
  it("keeps amounts the user already entered and does not duplicate lines", () => {
    const existing = [{ catalog_id: "a", amount: 70, unit: "vol%" }];
    const lines = linesFromSelection([{ id: "a", name: "A", category: "x", phase: "liquid" }, { id: "b", name: "B", category: "x", phase: "liquid" }], existing);
    expect(lines).toEqual([{ catalog_id: "a", amount: 70, unit: "vol%" }, { catalog_id: "b", amount: 0, unit: "wt%" }]);
  });
});
