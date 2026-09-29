import { DENSITY, FLASH, SULFUR, UNITS } from "../test/fixtures";
import { convertDelta, convertValue, toDisplay, unitLabel } from "./units";

describe("convertValue / convertDelta", () => {
  it("honours offsets for absolute temperatures", () => {
    expect(convertValue(UNITS, "temperature", 373.15, "K", "degC")).toBeCloseTo(100, 10);
    expect(convertValue(UNITS, "temperature", 212, "degF", "degC")).toBeCloseTo(100, 10);
    expect(convertValue(UNITS, "temperature", 0, "degC", "degF")).toBeCloseTo(32, 10);
  });
  it("ignores offsets for differences and uncertainties", () => {
    expect(convertDelta(UNITS, "temperature", 6, "K", "degC")).toBeCloseTo(6, 12);
    expect(convertDelta(UNITS, "temperature", 5, "K", "degF")).toBeCloseTo(9, 12);
  });
  it("returns null for units missing from the table", () => {
    expect(convertValue(UNITS, "temperature", 1, "K", "degR")).toBeNull();
    expect(convertDelta(UNITS, "pressure", 1, "Pa", "bar")).toBeNull();
    expect(convertValue(UNITS, "density", 836, "kg/m3", "kg/m3")).toBe(836);
  });
});

describe("toDisplay", () => {
  it("applies the user's preferred unit", () => {
    const d = toDisplay(UNITS, { temperature: "degF" }, FLASH, 333.15, "K");
    expect(d.unit).toBe("degF");
    expect(d.value).toBeCloseTo(140, 8);
  });
  it("falls back to the property's display unit", () => {
    const d = toDisplay(UNITS, {}, FLASH, 333.15, "K");
    expect(d).toEqual({ value: expect.closeTo(60, 8), unit: "degC" });
  });
  it("reports the display unit even for a missing value", () => {
    expect(toDisplay(UNITS, {}, FLASH, null, "K")).toEqual({ value: null, unit: "degC" });
  });
  it("converts uncertainties without the offset", () => {
    expect(toDisplay(UNITS, {}, FLASH, 6, "K", true).value).toBeCloseTo(6, 12);
  });
  it("never converts composition bases and keeps canonical units when conversion is impossible", () => {
    expect(toDisplay(UNITS, { composition: "vol%" }, SULFUR, 0.5, "wt%")).toEqual({ value: 0.5, unit: "wt%" });
    expect(toDisplay(UNITS, { density: "lb/ft3" }, DENSITY, 836, "kg/m3")).toEqual({ value: 836, unit: "kg/m3" });
    expect(toDisplay(UNITS, {}, undefined, 1, "Pa")).toEqual({ value: 1, unit: "Pa" });
  });
});

describe("unitLabel", () => {
  it("renders typographic unit labels", () => {
    expect(unitLabel("degC")).toBe("°C");
    expect(unitLabel("mm2/s")).toBe("mm²/s");
    expect(unitLabel("-")).toBe("");
    expect(unitLabel("wt%")).toBe("wt%");
  });
});
