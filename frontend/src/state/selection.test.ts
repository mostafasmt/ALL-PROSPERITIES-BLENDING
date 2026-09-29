import { MAX_SELECTION, useSelection } from "./selection";

const e = (id: string, phase = "liquid") => ({ id, name: id.toUpperCase(), category: "product", phase });

beforeEach(() => useSelection.getState().clear());

describe("catalog selection store", () => {
  it("adds any number of entries of any kind once, toggles and removes", () => {
    const s = useSelection.getState();
    s.add([e("kerosene_generic"), e("asphalt_50_70"), e("hydrogen", "gas")]);
    s.add(e("kerosene_generic"));
    expect(useSelection.getState().items.map((x) => x.id)).toEqual(["kerosene_generic", "asphalt_50_70", "hydrogen"]);
    s.toggle(e("hydrogen", "gas"));
    expect(useSelection.getState().has("hydrogen")).toBe(false);
    s.toggle(e("my_custom"));
    s.remove("asphalt_50_70");
    expect(useSelection.getState().items.map((x) => x.id)).toEqual(["kerosene_generic", "my_custom"]);
  });
  it("caps the selection", () => {
    useSelection.getState().add(Array.from({ length: MAX_SELECTION + 5 }, (_, i) => e(`m${i}`)));
    expect(useSelection.getState().items).toHaveLength(MAX_SELECTION);
  });
});
