import type { CurveDTO } from "../api/types";
import { curveSeries } from "./curves";

const curve = (supported: [number, number] | null): CurveDTO => ({
  curve_type: "TBP", basis: "volume", unit: "degC", pressure_pa: null, quality: "calculated", label: "blend", notes: [],
  points: [[0, 10], [50, 300], [80, 540], [90, 620], [100, 1200]], supported_range: supported,
});

describe("curveSeries", () => {
  it("returns one solid series when the whole curve is data-backed", () => {
    const s = curveSeries(curve(null), "tbp", "TBP", 0);
    expect(s).toHaveLength(1);
    expect(s[0].dashed).toBeFalsy();
  });
  it("splits at the supported range with a dashed tail in the same colour, joined at the boundary", () => {
    const s = curveSeries(curve([0, 82]), "tbp", "TBP", 0);
    expect(s.map((x) => x.id)).toEqual(["tbp", "tbp-tail"]);
    const [main, tail] = s;
    expect(main.points[main.points.length - 1][0]).toBe(82);
    expect(main.points[main.points.length - 1][1]).toBeCloseTo(540 + (2 / 10) * 80, 10);
    expect(tail.points[0]).toEqual(main.points[main.points.length - 1]);
    expect(tail.dashed).toBe(true);
    expect(tail.colorIndex).toBe(main.colorIndex);
  });
  it("handles an extrapolated front end", () => {
    const s = curveSeries(curve([10, 100]), "tbp", "TBP", 1);
    expect(s.map((x) => x.id)).toEqual(["tbp", "tbp-head"]);
    expect(s[1].points[s[1].points.length - 1][0]).toBe(10);
  });
});
