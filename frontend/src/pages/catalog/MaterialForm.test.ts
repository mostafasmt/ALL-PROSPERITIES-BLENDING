import { blankValues, materialSchema, parsePoints, toDoc, toValues, validCas } from "./MaterialForm";

describe("custom material form model", () => {
  it("validates CAS numbers including the check digit", () => {
    expect(validCas("7783-06-4")).toBe(true); // hydrogen sulfide
    expect(validCas("108-88-3")).toBe(true); // toluene
    expect(validCas("108-88-4")).toBe(false);
    expect(validCas("10888-3")).toBe(false);
  });

  it("requires only id, name, category and phase; unknown property values are left out", () => {
    const v = { ...blankValues(), id: "my_mix", name: "My mix" };
    v.properties = [
      { property: "density", value: "850", unit: "kg/m3", temperature: "15", quality: "measured", confidence: "high",
        uncertainty: "0.5", uncertainty_unit: "kg/m3", source: "LIMS 7", source_kind: "user", method: "" },
      { property: "sulfur", value: "", unit: "wt%", temperature: "", quality: "measured", confidence: "",
        uncertainty: "", uncertainty_unit: "wt%", source: "", source_kind: "user", method: "" },
    ];
    expect(materialSchema.safeParse(v).success).toBe(true);
    const doc = toDoc(v);
    expect(doc.properties).toEqual([expect.objectContaining({ property: "density", value: 850, unit: "kg/m3", temperature: 15,
      confidence: "high", uncertainty: 0.5, uncertainty_unit: "kg/m3", source: { kind: "user", reference: "LIMS 7", method: null } })]);
  });

  it("rejects bad ids, non-numeric values and compositions above 100 %", () => {
    const base = { ...blankValues(), id: "bad id!", name: "x" };
    expect(materialSchema.safeParse(base).success).toBe(false);
    const comp = { ...blankValues(), id: "m", name: "m", composition: [
      { component: "propane", name: "Propane", amount: "70" }, { component: "n_butane", name: "Butane", amount: "40" }] };
    const r = materialSchema.safeParse(comp);
    expect(r.success).toBe(false);
    expect(JSON.stringify(r.error?.issues)).toMatch(/sums to 110/);
    const nan = { ...blankValues(), id: "m", name: "m", properties: [{ property: "density", value: "abc", unit: "kg/m3",
      temperature: "", quality: "measured" as const, confidence: "" as const, uncertainty: "", uncertainty_unit: "",
      source: "", source_kind: "user", method: "" }] };
    expect(materialSchema.safeParse(nan).success).toBe(false);
  });

  it("round-trips a catalog document (composition, curves, metadata)", () => {
    const doc = { id: "lpg_x", name: "LPG X", category: "mixture", phase: "liquid", stream_role: "product",
      product_type: "lpg", cas: null, synonyms: ["LPG"], refinery_sections: ["gas_plant"], description: "",
      notes: "n", references: ["r1"], properties: [], property_curves: [], tags: ["t"],
      composition: [{ component: "propane_liq", amount: 60 }, { component: "n_butane_liq", amount: 40 }],
      composition_basis: "mass" as const,
      distillation: [{ type: "D86", basis: "volume" as const, unit: "degC", points: [[0, 30], [100, 60]] as [number, number][] }] };
    const back = toDoc(toValues(doc), doc);
    expect(back).toMatchObject({ id: "lpg_x", product_type: "lpg", synonyms: ["LPG"], refinery_sections: ["gas_plant"],
      composition: doc.composition, composition_basis: "mass", tags: ["t"], stream_role: "product" });
    expect(back.distillation[0].points).toEqual([[0, 30], [100, 60]]);
    expect(parsePoints("10, 200\n50;260\nbad\n90 330")).toEqual([[10, 200], [50, 260], [90, 330]]);
  });
});
