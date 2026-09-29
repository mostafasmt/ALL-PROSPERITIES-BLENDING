import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { CatalogSummary, SearchResult } from "../api/catalog";
import { useSelection } from "../state/selection";
import { DENSITY, SULFUR, UNITS } from "../test/fixtures";
import Catalog from "./Catalog";

const notify = vi.fn();
const handleError = vi.fn();
vi.mock("../state/AppContext", () => ({
  useApp: () => ({
    units: UNITS, prefs: { units: {} }, properties: [DENSITY, SULFUR], propertyById: { density: DENSITY, sulfur: SULFUR },
    project: { id: "p1", name: "Demo" }, notify, handleError,
  }),
}));

const summary = { score: 100, ready: true, counts: { known: 3, correlated: 0, estimated: 0, unreliable: 0, missing: 0 },
  missing_required: [], estimated_required: [], profile: "generic" };
function entry(id: string, name: string, phase: string, category = "product"): CatalogSummary {
  return { id, name, category, phase, product_type: null, family: null, origin: "builtin", pack: "apb", cas: null, formula: null,
    template: true, read_only: true, tags: [], sections: [], property_count: 3, version: 1, synonyms: [], has_composition: false,
    has_distillation: false, updated_at: "2026-01-01T00:00:00Z",
    completeness: { ...summary, headline: { density: { value: 800, unit: "kg/m3", temperature: 288.15, quality: "estimated" } } } };
}
const ALL = [entry("kerosene_generic", "Kerosene (generic)", "liquid"), entry("asphalt_50_70", "Asphalt 50/70", "liquid"),
  entry("hydrogen", "Hydrogen", "gas", "pure_component")];

let calls: { url: string; method: string; body: unknown }[] = [];
function respond(url: string, method: string): unknown {
  const u = new URL(url, "http://x");
  if (u.pathname === "/api/v1/catalog/taxonomy") {
    return { categories: ["product"], phases: ["liquid", "gas"], origins: ["builtin"], product_types: [],
      refinery_sections: [{ id: "fcc", label: "FCC", group: "", description: "" }], families: [], profiles: [], estimators: [] };
  }
  if (u.pathname === "/api/v1/catalog/materials" && method === "GET") {
    const q = (u.searchParams.get("q") ?? "").toLowerCase();
    const phases = u.searchParams.getAll("phase");
    const items = ALL.filter((e) => (!q || e.name.toLowerCase().includes(q)) && (!phases.length || phases.includes(e.phase)));
    const res: SearchResult = { total: items.length, offset: 0, limit: 50, items,
      facets: { category: [{ value: "product", count: 2 }, { value: "pure_component", count: 1 }],
        phase: [{ value: "liquid", count: 2 }, { value: "gas", count: 1 }], product_type: [], family: [],
        origin: [{ value: "builtin", count: 3 }] } };
    return res;
  }
  if (u.pathname.endsWith("/materials/from-catalog")) return { added: ["kerosene_generic", "hydrogen"], updated: [] };
  throw new Error(`unexpected ${method} ${url}`);
}

beforeEach(() => {
  calls = [];
  useSelection.getState().clear();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify(respond(url, method)), { status: 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><Catalog /></QueryClientProvider>);
}
const lastSearch = () => {
  const s = calls.filter((c) => c.url.startsWith("/api/v1/catalog/materials?"));
  return new URL(s[s.length - 1].url, "http://x").searchParams;
};

describe("Catalog page", () => {
  it("lists catalog materials with facets, completeness and headline values", async () => {
    renderPage();
    expect(await screen.findByText("3 materials")).toBeInTheDocument();
    expect(screen.getByText("Kerosene (generic)")).toBeInTheDocument();
    expect(screen.getAllByRole("meter")[0]).toHaveAttribute("aria-valuenow", "100");
    const phase = screen.getByText("Phase", { selector: "legend" }).closest("fieldset")!;
    expect(within(phase).getByText("gas")).toBeInTheDocument();
  });

  it("searches as the user types", async () => {
    renderPage();
    await screen.findByText("3 materials");
    fireEvent.change(screen.getByLabelText("search catalog"), { target: { value: "kero" } });
    expect(await screen.findByText("1 material")).toBeInTheDocument();
    expect(lastSearch().get("q")).toBe("kero");
    expect(lastSearch().get("sort")).toBe("relevance");
  });

  it("filters by a facet", async () => {
    renderPage();
    await screen.findByText("3 materials");
    const phase = screen.getByText("Phase", { selector: "legend" }).closest("fieldset")!;
    fireEvent.click(within(phase).getByRole("checkbox", { name: /gas/ }));
    expect(await screen.findByText("1 material")).toBeInTheDocument();
    expect(lastSearch().getAll("phase")).toEqual(["gas"]);
  });

  it("selects materials of any kind and adds them to the project", async () => {
    renderPage();
    await screen.findByText("3 materials");
    fireEvent.click(screen.getByLabelText("select Kerosene (generic)"));
    fireEvent.click(screen.getByLabelText("select Hydrogen"));
    expect(useSelection.getState().items.map((x) => x.id)).toEqual(["kerosene_generic", "hydrogen"]);
    const tray = screen.getByLabelText("selected materials");
    expect(within(tray).getByText(/2 selected/)).toBeInTheDocument();
    expect(within(tray).getByText(/vol% is not a common basis/)).toBeInTheDocument(); // gas + liquid hint
    fireEvent.click(within(tray).getByRole("button", { name: /Add to project/ }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith(expect.stringMatching(/Added 2 material/), "success"));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/v1/projects/p1/materials/from-catalog");
    expect(post.body).toEqual({ catalog_ids: ["kerosene_generic", "hydrogen"], replace: false });
    expect(within(tray).getByRole("link", { name: /Blend selected/ })).toHaveAttribute("href", "#/blend?from=selection");
  });
});
