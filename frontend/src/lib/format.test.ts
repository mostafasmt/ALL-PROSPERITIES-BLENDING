import { fmt, fmtPct, fmtUnc, kelvinToC, niceTicks } from "./format";

describe("fmt", () => {
  it("uses significant figures without false precision", () => {
    expect(fmt(836.04, 4)).toBe("836");
    expect(fmt(0.83643)).toBe("0.83643");
    expect(fmt(2.5, 5)).toBe("2.5");
    expect(fmt(100, 3)).toBe("100");
  });
  it("switches to exponent notation for very large and very small magnitudes", () => {
    expect(fmt(1.5e7, 3)).toBe("1.5e7");
    expect(fmt(2.7e-5, 3)).toBe("2.7e-5");
  });
  it("renders missing and non-finite values explicitly", () => {
    expect(fmt(null)).toBe("—");
    expect(fmt(undefined)).toBe("—");
    expect(fmt(Number.NaN)).toBe("—");
    expect(fmt(Infinity)).toBe("∞");
    expect(fmt(-Infinity)).toBe("−∞");
    expect(fmt(0)).toBe("0");
  });
});

describe("fmtUnc / fmtPct / kelvinToC", () => {
  it("rounds uncertainties to two significant figures (GUM)", () => {
    expect(fmtUnc(0.27349)).toBe("0.27");
    expect(fmtUnc(16.4)).toBe("16");
    expect(fmtUnc(0)).toBe("0");
    expect(fmtUnc(null)).toBe("—");
    expect(fmtUnc(Number.POSITIVE_INFINITY)).toBe("—");
  });
  it("formats percentages and converts kelvin", () => {
    expect(fmtPct(99.3937)).toBe("99.39 %");
    expect(fmtPct(null)).toBe("—");
    expect(kelvinToC(273.15)).toBe(0);
    expect(kelvinToC(null)).toBeNull();
  });
});

describe("niceTicks", () => {
  it("produces 1-2-5 steps covering the range", () => {
    const t = niceTicks(0, 1239.5, 5);
    expect(t[0]).toBe(0);
    expect(t[t.length - 1]).toBeGreaterThanOrEqual(1239.5);
    const steps = new Set(t.slice(1).map((v, i) => v - t[i]));
    expect(steps.size).toBe(1);
    expect([100, 200, 500]).toContain([...steps][0]);
  });
  it("always ends at or above the maximum and starts at or below the minimum", () => {
    for (const [lo, hi] of [[0, 100], [-47.3, 12.2], [0.001, 0.0093], [273.15, 1512.7], [30, 1239.5]]) {
      const t = niceTicks(lo, hi, 5);
      expect(t[0]).toBeLessThanOrEqual(lo);
      expect(t[t.length - 1]).toBeGreaterThanOrEqual(hi);
      expect(t.length).toBeLessThanOrEqual(12);
    }
    expect(niceTicks(0, 100, 5)).toEqual([0, 20, 40, 60, 80, 100]);
  });
  it("pads a degenerate range and rejects non-finite input", () => {
    expect(niceTicks(5, 5).length).toBeGreaterThan(1);
    expect(niceTicks(0, 0).length).toBeGreaterThan(1);
    expect(niceTicks(Number.NaN, 1)).toEqual([]);
  });
});
