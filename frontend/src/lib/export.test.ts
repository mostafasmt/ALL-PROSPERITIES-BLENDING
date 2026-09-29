import { csvCell, downloadCsv, downloadJson, toCsv } from "./export";

describe("CSV export", () => {
  it("neutralises spreadsheet formula injection in text cells", () => {
    for (const bad of ["=HYPERLINK(\"x\")", "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "\rcmd"]) {
      const out = csvCell(bad);
      expect(out.replace(/^"/, "").startsWith("'")).toBe(true);
    }
  });
  it("leaves numbers (including negatives) numeric", () => {
    expect(csvCell(-14.7)).toBe("-14.7");
    expect(csvCell(0)).toBe("0");
  });
  it("quotes separators, quotes and newlines", () => {
    expect(csvCell("a,b")).toBe('"a,b"');
    expect(csvCell('say "hi"')).toBe('"say ""hi"""');
    expect(csvCell("two\nlines")).toBe('"two\nlines"');
    expect(csvCell(null)).toBe("");
    expect(csvCell(undefined)).toBe("");
  });
  it("builds a table with a header row in column order", () => {
    const csv = toCsv(["cut", "yield"], [{ cut: "Kerosene", yield: 7.7 }, { cut: "=evil()", yield: null }]);
    expect(csv).toBe("cut,yield\nKerosene,7.7\n'=evil(),\n");
  });
});

describe("downloads", () => {
  it("creates a blob link and clicks it", () => {
    const create = vi.fn(() => "blob:x");
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    downloadCsv("a.csv", ["x"], [{ x: 1 }]);
    downloadJson("a.json", { x: 1 });
    expect(create).toHaveBeenCalledTimes(2);
    expect(click).toHaveBeenCalledTimes(2);
    click.mockRestore();
  });
});
