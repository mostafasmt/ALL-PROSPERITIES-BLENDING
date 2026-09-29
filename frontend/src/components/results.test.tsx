import { fireEvent, render, screen, within } from "@testing-library/react";
import { DENSITY, FLASH, result, UNITS } from "../test/fixtures";
import { PropertyDetail, PropertyResultsTable, SpecReportTable, propertyLabel } from "./results";

vi.mock("../state/AppContext", () => ({
  useApp: () => ({ units: UNITS, prefs: { units: {} }, propertyById: { flash_point: FLASH, density: DENSITY } }),
}));

const flash = result({
  property_id: "flash_point", name: "Flash point", value: 334.33, unit: "K", confidence: "low", quality: "correlated",
  uncertainty: { std: 3, expanded: 6, coverage_factor: 2, low: null, high: null, basis: "linear", lower_bound: true },
  issues: [{ severity: "warning", code: "W", message: "check" }],
});
const freeze = result({ property_id: "flash_point", key: "freeze", name: "Freezing point", status: "missing", confidence: "unreliable" });
const dens = result({ property_id: "density", name: "Density", value: 836, unit: "kg/m3", temperature: 288.15,
  uncertainty: { std: 0.95, expanded: 1.9, coverage_factor: 2, low: null, high: null, basis: "linear" } });

describe("PropertyResultsTable", () => {
  it("shows values in display units, uncertainty (lower bounds marked) and status labels", () => {
    render(<PropertyResultsTable results={[flash, freeze, dens]} />);
    const row = screen.getByText("Flash point").closest("tr")!;
    expect(within(row).getByText("61.18")).toBeInTheDocument();
    expect(within(row).getByText("≥ 6")).toBeInTheDocument();
    expect(within(row).getByText("°C")).toBeInTheDocument();
    const missing = screen.getByText("Freezing point").closest("tr")!;
    expect(within(missing).getByText("missing")).toBeInTheDocument();
    expect(within(missing).getByText("°C")).toBeInTheDocument(); // unit shown even without a value
    expect(within(screen.getByText("Density @ 15 °C").closest("tr")!).getByText("1.9")).toBeInTheDocument();
  });
  it("filters by text and by 'needs attention', and reports selection", () => {
    const onSelect = vi.fn();
    render(<PropertyResultsTable results={[flash, freeze, dens]} onSelect={onSelect} />);
    fireEvent.change(screen.getByLabelText("filter properties"), { target: { value: "dens" } });
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("filter properties"), { target: { value: "" } });
    fireEvent.click(screen.getByLabelText(/only items needing attention/));
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Flash point"));
    expect(onSelect).toHaveBeenCalledWith("flash_point");
  });
});

describe("PropertyDetail", () => {
  it("explains a lower-bound uncertainty in words", () => {
    render(<PropertyDetail result={flash} />);
    expect(screen.getByText(/U ≥ 6 \(k = 2, lower bound\)/)).toBeInTheDocument();
    expect(screen.getByText("check")).toBeInTheDocument();
  });
});

describe("propertyLabel", () => {
  it("appends the temperature in °C when the property is temperature-dependent", () => {
    expect(propertyLabel({ name: "Kinematic viscosity", temperature: 313.15 })).toBe("Kinematic viscosity @ 40 °C");
    expect(propertyLabel({ name: "Sulfur", temperature: null })).toBe("Sulfur");
  });
});

describe("PropertyDetail trace and caveats", () => {
  it("shows assumptions, missing components, measured-vs-calculated and a nested trace", () => {
    const r = result({
      property_id: "density", name: "Density", value: 840, unit: "kg/m3", status: "measured", calculated_value: 836,
      assumptions: ["ideal mixing"], missing_components: ["LCO"],
      trace: { method_id: "linear", method_name: "Volume-weighted", reference: "API MPMS 12.3", equation: "ρ = Σ φ ρ",
        inputs: [{ label: "ULSD", value: 830, unit: "kg/m3", quality: "measured", material_id: null, property_id: null }], parameters: {}, intermediates: {},
        children: [{ method_id: "sg", method_name: "SG from API", reference: null, equation: null, inputs: [], parameters: {},
          intermediates: {}, children: [] }] },
    });
    render(<PropertyDetail result={r} />);
    expect(screen.getByText("ideal mixing")).toBeInTheDocument();
    expect(screen.getByText("LCO")).toBeInTheDocument();
    expect(screen.getByText("Calculated (for comparison)")).toBeInTheDocument();
    expect(screen.getByText("ULSD")).toBeInTheDocument();
    fireEvent.click(screen.getByText(/derived input: SG from API/));
    expect(screen.getByText("SG from API")).toBeInTheDocument();
  });
});

describe("SpecReportTable", () => {
  it("shows limits and values in display units with a verdict label per row", () => {
    render(<SpecReportTable report={{ spec_id: "en590", spec_name: "EN 590", status: "marginal", checks: [
      { property_id: "flash_point", name: "Flash point", unit: "K", min: 328.15, max: null, value: 334.33, low: null, high: null,
        expanded_uncertainty: 12, status: "marginal", margin: 6.18, message: "within uncertainty of the limit", temperature: null },
      { property_id: "density", name: "Density", unit: "kg/m3", min: 820, max: 845, value: null, low: 830, high: 850,
        expanded_uncertainty: null, status: "unknown", margin: null, message: "range straddles the limit", temperature: 288.15 },
    ] }} />);
    const fp = screen.getByText("Flash point").closest("tr")!;
    expect(within(fp).getByText("55")).toBeInTheDocument();
    expect(within(fp).getByText("61.18")).toBeInTheDocument();
    expect(within(fp).getByText("°C")).toBeInTheDocument();
    expect(screen.getAllByText("marginal")).toHaveLength(2); // overall + row
    expect(screen.getByText("830 – 850")).toBeInTheDocument();
    expect(screen.getByText("Density @ 15 °C")).toBeInTheDocument();
  });
});
