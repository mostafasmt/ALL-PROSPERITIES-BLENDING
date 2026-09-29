import { fireEvent, render, screen } from "@testing-library/react";
import { BarChart, FlowDiagram, LineChart } from "./charts";

const tbp: [number, number][] = [[0, 30], [50, 440], [70, 580]];
const tail: [number, number][] = [[70, 580], [90, 810], [100, 1240]];

describe("LineChart", () => {
  it("shows no legend box for a single series (the title names it)", () => {
    const { container } = render(<LineChart title="TBP" xLabel="%" yLabel="°C" series={[{ id: "a", label: "TBP", points: tbp }]} />);
    expect(container.querySelector(".legend")).toBeNull();
    expect(screen.getByRole("img", { name: "TBP: °C vs %" })).toBeInTheDocument();
  });
  it("shows a legend for two or more series and draws unmeasured parts dashed in the entity's colour", () => {
    const { container } = render(<LineChart title="TBP" xLabel="%" yLabel="°C" series={[
      { id: "m", label: "measured", points: tbp }, { id: "x", label: "extrapolated", points: tail, dashed: true, colorIndex: 0 }]} />);
    expect(screen.getByLabelText("legend")).toHaveTextContent("measured");
    const paths = container.querySelectorAll("svg[role=img] path");
    expect(paths).toHaveLength(2);
    expect(paths[1].getAttribute("stroke-dasharray")).toBe("6 4");
    expect(paths[0].getAttribute("stroke")).toBe(paths[1].getAttribute("stroke"));
  });
  it("offers a table view with every x value", () => {
    render(<LineChart title="TBP" xLabel="%" yLabel="°C" series={[{ id: "a", label: "TBP", points: tbp }]} />);
    fireEvent.click(screen.getByText("Table view"));
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(1 + tbp.length);
    expect(rows[2]).toHaveTextContent("440");
  });
  it("moves the crosshair with the keyboard and shows a tooltip", () => {
    render(<LineChart title="TBP" xLabel="%" yLabel="°C" series={[{ id: "a", label: "TBP", points: tbp }]} />);
    const svg = screen.getByRole("img");
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(screen.getByRole("status")).toHaveTextContent("%: 0");
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(screen.getByRole("status")).toHaveTextContent("%: 50");
    fireEvent.keyDown(svg, { key: "ArrowLeft" });
    expect(screen.getByRole("status")).toHaveTextContent("%: 0");
    fireEvent.keyDown(svg, { key: "Enter" });
    fireEvent.blur(svg);
    expect(screen.queryByRole("status")).toBeNull();
  });
  it("draws cut-point markers and handles empty data", () => {
    const { container, rerender } = render(<LineChart title="t" xLabel="x" yLabel="y" series={[{ id: "a", label: "a", points: tbp }]}
      markers={[{ x: 20, label: "180 °C" }]} />);
    expect(container.querySelector(".marker-label")).toHaveTextContent("180 °C");
    rerender(<LineChart title="t" xLabel="x" yLabel="y" series={[{ id: "a", label: "a", points: [] }]} />);
    expect(screen.getByText("No data to plot.")).toBeInTheDocument();
  });
});

describe("BarChart", () => {
  it("renders grouped bars with a legend and a table view", () => {
    const { container } = render(<BarChart title="Cut yields" unit="%" categories={["Naphtha", "Residue"]}
      series={[{ id: "v", label: "vol%", values: [10, 34.3] }, { id: "w", label: "wt%", values: [8, null] }]} />);
    expect(container.querySelectorAll("svg path").length).toBe(3); // null value draws no bar
    fireEvent.click(screen.getByText("Table view"));
    expect(screen.getAllByRole("row")).toHaveLength(3);
    expect(screen.getByText("34.3")).toBeInTheDocument();
  });
});

describe("FlowDiagram", () => {
  const nodes = ["receipt", "tank", "cdu", "nht", "ref", "blender", "terminal"].map((id, i) => ({
    id, name: `${id} node with a long name`, type: i === 0 ? "receipt" : i === 6 ? "dispatch" : "unit",
    status: "closed" as const }));
  const edges = nodes.slice(1).map((n, i) => ({ id: `e${i}`, name: `s${i}`, source: nodes[i].id, target: n.id,
    flow: i === 2 ? null : 1000 * (i + 1), role: i === 5 ? "product" : "intermediate" }));

  it("lays out columns without overlap and truncates long names with a full-name tooltip", () => {
    const { container } = render(<FlowDiagram nodes={nodes} edges={edges} />);
    const xs = [...container.querySelectorAll("g[transform]")].map((g) =>
      Number(/translate\(([\d.]+),/.exec(g.getAttribute("transform") ?? "")?.[1]));
    const sorted = [...xs].sort((a, b) => a - b);
    sorted.slice(1).forEach((x, i) => expect(x - sorted[i]).toBeGreaterThanOrEqual(132));
    expect(container.querySelector(".flow-name")?.textContent).toMatch(/…$/);
    expect(container.querySelector("path[stroke-dasharray]")).not.toBeNull(); // unmeasured stream
  });
  it("lists unmeasured streams in the table view", () => {
    render(<FlowDiagram nodes={nodes} edges={edges} />);
    fireEvent.click(screen.getByText("Table view"));
    expect(screen.getByText("unmeasured")).toBeInTheDocument();
  });
});
