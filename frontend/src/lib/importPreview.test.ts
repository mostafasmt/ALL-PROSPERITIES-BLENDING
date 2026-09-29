import type { PropertyDef, UnitsDTO } from "../api/types";
import { DENSITY, FLASH, SULFUR, UNITS } from "../test/fixtures";
import { parseCsv, previewRows, unitStatus } from "./importPreview";

const units: UnitsDTO = { ...UNITS, composition: { reference_unit: "wt%", units: [{ unit: "wt%", factor: 1, offset: 0 },
  { unit: "mg/kg", factor: 1e-4, offset: 0 }] } };
const props: PropertyDef[] = [{ ...DENSITY, name: "Density", aliases: ["rho"], units: ["kg/m3", "g/cm3"] },
  { ...FLASH, name: "Flash point", units: ["degC", "K", "degF"] }, { ...SULFUR, name: "Sulfur", units: ["wt%", "mg/kg"] }];

describe("import preview", () => {
  it("accepts a clean long-format file and counts materials and values", () => {
    const csv = "material_id,material_name,property,value,unit,temperature,quality,confidence,uncertainty,source\n"
      + "k1,Kero,density,801.2,kg/m3,15,measured,high,0.3,LIMS 1\nk1,Kero,flash_point,43,degC,,measured,,1,ASTM D56\n"
      + "k2,Diesel,rho,835,kg/m3,15,,,,\n";
    const p = previewRows(parseCsv(csv), props, units);
    expect(p.layout).toBe("long");
    expect(p.materials).toEqual(["k1", "k2"]);
    expect(p.propertyCount).toBe(3);
    expect(p.issues.filter((i) => i.severity === "error")).toEqual([]);
    // no source and no quality: a warning, because provenance would default to 'measured'
    expect(p.issues).toContainEqual(expect.objectContaining({ row: 4, severity: "warning" }));
  });

  it("rejects incompatible units, unknown properties, bad numbers and bad labels", () => {
    const csv = "material_id,property,value,unit,quality,confidence\n"
      + "a,density,720,degC,measured,high\n" // temperature unit for a density
      + "a,sulfur,12,kg/m3,measured,high\n" // density unit for a composition
      + "a,octane_flux,1,-,measured,high\n" // unknown property
      + "a,density,abc,kg/m3,measured,high\n" // not a number
      + "a,density,720,kg/m3,guessed,sure\n"; // invalid quality / confidence
    const errs = previewRows(parseCsv(csv), props, units).issues.filter((i) => i.severity === "error");
    expect(errs.map((e) => e.row)).toEqual([2, 3, 4, 5, 6, 6]);
    expect(errs[0].message).toMatch(/not a density unit/);
    expect(errs[1].message).toMatch(/not a composition unit/);
    expect(errs[2].message).toMatch(/unknown property/);
    expect(errs[3].message).toMatch(/not a number/);
  });

  it("validates composition rows: wt%/vol%/mol% only and one basis per material", () => {
    const csv = "material_id,property,component,value,unit\n"
      + "mix,,propane,60,mol%\nmix,,n_butane,40,wt%\nmix2,,propane,50,kg\n";
    const p = previewRows(parseCsv(csv), props, units);
    expect(p.compositionRows).toBe(3);
    expect(p.issues.map((i) => i.message).join("\n")).toMatch(/mixes mole and mass bases/);
    expect(p.issues.map((i) => i.message).join("\n")).toMatch(/must be wt%, vol% or mol%/);
  });

  it("maps wide-format headers to properties and flags columns that are not properties", () => {
    const csv = "material_id,material_name,density [kg/m3],flash_point [degC],colour\nd1,Diesel,835,62,pale\n";
    const p = previewRows(parseCsv(csv), props, units);
    expect(p.layout).toBe("wide");
    expect(p.propertyCount).toBe(2);
    expect(p.issues).toEqual([expect.objectContaining({ severity: "warning", message: expect.stringMatching(/colour/) })]);
  });

  it("reads JSON documents, lists and catalog packs", () => {
    const pack = { pack: { id: "x" }, materials: [{ id: "a", properties: [{}, {}] }, { id: "b", composition: [{}] }] };
    const p = previewRows({ format: "json", columns: [], rows: [], sheets: [], json: pack }, props, units);
    expect(p).toMatchObject({ layout: "json", materials: ["a", "b"], propertyCount: 2, compositionRows: 1 });
    const bad = previewRows({ format: "json", columns: [], rows: [], sheets: [], json: [{ name: "no id" }] }, props, units);
    expect(bad.issues[0]).toMatchObject({ severity: "error" });
  });

  it("classifies units by dimension", () => {
    expect(unitStatus(props[0], "g/cm3", units)).toBe("ok");
    expect(unitStatus(props[0], "degF", units)).toBe("wrong");
    expect(unitStatus(props[0], "slug/ft3", units)).toBe("unknown");
    expect(unitStatus(props[0], "", units)).toBe("ok");
  });
});
