// Accessible SVG charts: line (crosshair tooltip), horizontal grouped bars, and a flow diagram.
// Colour roles come from CSS variables (--series-1..3, --grid, --axis, ink tokens) defined for light and dark.
// Every chart offers a table view, so no value is reachable only through colour or hover.

import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { fmt, niceTicks } from "../lib/format";

export interface LineSeries {
  id: string;
  label: string;
  points: [number, number][];
  dashed?: boolean;
  /** Colour slot (0-based); defaults to the series index. Lets two parts of one entity share its colour. */
  colorIndex?: number;
}

const seriesColor = (s: LineSeries, i: number) => `var(--series-${((s.colorIndex ?? i) % 3) + 1})`;

interface LineChartProps {
  title: string;
  series: LineSeries[];
  xLabel: string;
  yLabel: string;
  markers?: { x: number; label: string }[];
  height?: number;
}

const W = 720;
const M = { left: 58, right: 18, top: 20, bottom: 42 };

function interp(points: [number, number][], x: number): number | null {
  if (!points.length) return null;
  const pts = [...points].sort((a, b) => a[0] - b[0]);
  if (x < pts[0][0] || x > pts[pts.length - 1][0]) return null;
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    if (x <= x1) return x1 === x0 ? y1 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  }
  return pts[pts.length - 1][1];
}

export function LineChart({ title, series, xLabel, yLabel, markers = [], height = 320 }: LineChartProps) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [hoverX, setHoverX] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const H = height;
  const all = series.flatMap((s) => s.points);
  const { xmin, xmax, ymin, ymax, xt, yt } = useMemo(() => {
    const xs = all.map((p) => p[0]).concat(markers.map((m) => m.x));
    const ys = all.map((p) => p[1]);
    const xTicks = niceTicks(Math.min(...xs), Math.max(...xs), 6);
    const yTicks = niceTicks(Math.min(...ys), Math.max(...ys), 5);
    return { xmin: xTicks[0], xmax: xTicks[xTicks.length - 1], ymin: yTicks[0], ymax: yTicks[yTicks.length - 1],
      xt: xTicks, yt: yTicks };
  }, [all, markers]);
  if (!all.length) return <p className="muted">No data to plot.</p>;
  const sx = (x: number) => M.left + ((x - xmin) / (xmax - xmin || 1)) * (W - M.left - M.right);
  const sy = (y: number) => H - M.bottom - ((y - ymin) / (ymax - ymin || 1)) * (H - M.top - M.bottom);
  const invX = (px: number) => xmin + ((px - M.left) / (W - M.left - M.right)) * (xmax - xmin);
  const xGrid = Array.from(new Set(all.map((p) => p[0]))).sort((a, b) => a - b);

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return;
    const px = ((e.clientX - rect.left) / rect.width) * W;
    const x = invX(px);
    setHoverX(x < xmin || x > xmax ? null : x);
  };
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    if (hoverX === null) {  // first press lands on the first (or last) point
      setHoverX(e.key === "ArrowRight" ? xGrid[0] : xGrid[xGrid.length - 1]);
      return;
    }
    const idx = xGrid.findIndex((v) => v >= hoverX - 1e-9);
    const next = e.key === "ArrowRight" ? Math.min(idx + 1, xGrid.length - 1) : Math.max(idx - 1, 0);
    setHoverX(xGrid[next]);
  };
  const tooltipLeft = hoverX === null ? 0 : (sx(hoverX) / W) * 100;

  return (
    <figure className="chart">
      <figcaption className="chart-head">
        <span className="chart-title">{title}</span>
        {series.length >= 2 && (
          <span className="legend" aria-label="legend">
            {series.map((s, i) => (
              <span key={s.id} className="legend-item">
                <svg width="22" height="10" aria-hidden="true">
                  <line x1="1" y1="5" x2="21" y2="5" stroke={seriesColor(s, i)} strokeWidth="2"
                    strokeDasharray={s.dashed ? "5 3" : undefined} strokeLinecap="round" />
                </svg>
                {s.label}
              </span>
            ))}
          </span>
        )}
        <button type="button" className="link small" onClick={() => setView(view === "chart" ? "table" : "chart")}>
          {view === "chart" ? "Table view" : "Chart view"}
        </button>
      </figcaption>
      {view === "table" ? (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>{xLabel}</th>{series.map((s) => <th key={s.id}>{s.label}</th>)}</tr></thead>
            <tbody>
              {xGrid.map((x) => (
                <tr key={x}><td className="num">{fmt(x, 4)}</td>
                  {series.map((s) => <td key={s.id} className="num">{fmt(interp(s.points, x), 5)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="chart-plot">
          <svg ref={svgRef} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}: ${yLabel} vs ${xLabel}`}
            tabIndex={0} onPointerMove={onMove} onPointerLeave={() => setHoverX(null)} onKeyDown={onKey}
            onBlur={() => setHoverX(null)}>
            {yt.map((t) => (
              <g key={`y${t}`}>
                <line x1={M.left} x2={W - M.right} y1={sy(t)} y2={sy(t)} className="grid" />
                <text x={M.left - 8} y={sy(t)} className="tick" textAnchor="end" dominantBaseline="middle">{fmt(t, 4)}</text>
              </g>
            ))}
            {xt.map((t) => (
              <text key={`x${t}`} x={sx(t)} y={H - M.bottom + 16} className="tick" textAnchor="middle">{fmt(t, 4)}</text>
            ))}
            <line x1={M.left} x2={W - M.right} y1={H - M.bottom} y2={H - M.bottom} className="axis" />
            <text x={(M.left + W - M.right) / 2} y={H - 6} className="axis-label" textAnchor="middle">{xLabel}</text>
            <text x={14} y={(M.top + H - M.bottom) / 2} className="axis-label" textAnchor="middle"
              transform={`rotate(-90 14 ${(M.top + H - M.bottom) / 2})`}>{yLabel}</text>
            {markers.map((m) => (
              <g key={`m${m.x}${m.label}`}>
                <line x1={sx(m.x)} x2={sx(m.x)} y1={M.top} y2={H - M.bottom} className="marker-line" />
                <text x={sx(m.x) + 3} y={M.top + 10} className="marker-label">{m.label}</text>
              </g>
            ))}
            {series.map((s, i) => {
              const pts = [...s.points].sort((a, b) => a[0] - b[0]);
              const d = pts.map((p, k) => `${k ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
              return (
                <path key={s.id} d={d} fill="none" stroke={seriesColor(s, i)} strokeWidth={2}
                  strokeLinejoin="round" strokeLinecap="round" strokeDasharray={s.dashed ? "6 4" : undefined} />
              );
            })}
            {hoverX !== null && (
              <g>
                <line x1={sx(hoverX)} x2={sx(hoverX)} y1={M.top} y2={H - M.bottom} className="crosshair" />
                {series.map((s, i) => {
                  const y = interp(s.points, hoverX);
                  return y === null ? null : (
                    <circle key={s.id} cx={sx(hoverX)} cy={sy(y)} r={4} fill={seriesColor(s, i)}
                      stroke="var(--surface-1)" strokeWidth={2} />
                  );
                })}
              </g>
            )}
          </svg>
          {hoverX !== null && (
            <div className="tooltip" style={{ left: `min(${tooltipLeft}%, calc(100% - 200px))` }} role="status">
              <div className="tooltip-title">{xLabel}: {fmt(hoverX, 4)}</div>
              {series.map((s, i) => (
                <div key={s.id} className="tooltip-row">
                  <span className="swatch" style={{ background: seriesColor(s, i) }} />
                  <span>{s.label}</span>
                  <span className="num">{fmt(interp(s.points, hoverX), 5)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </figure>
  );
}

// ------------------------------------------------------------------ horizontal grouped bars
export interface BarSeries {
  id: string;
  label: string;
  values: (number | null)[];
}

export function BarChart({ title, categories, series, unit }:
  { title: string; categories: string[]; series: BarSeries[]; unit: string }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [hover, setHover] = useState<{ c: number; s: number } | null>(null);
  const barH = 16;
  const gap = 2;
  const groupPad = 14;
  const labelW = 170;
  const groupH = series.length * barH + (series.length - 1) * gap;
  const H = categories.length * (groupH + groupPad) + 30;
  const max = Math.max(1e-9, ...series.flatMap((s) => s.values.filter((v): v is number => v !== null)));
  const ticks = niceTicks(0, max, 5);
  const tmax = ticks[ticks.length - 1];
  const plotW = W - labelW - 60;
  const sx = (v: number) => (v / tmax) * plotW;

  const bar = (x0: number, y: number, w: number) => {
    const r = Math.min(4, w / 2, barH / 2);
    return `M${x0},${y}h${Math.max(w - r, 0)}a${r},${r} 0 0 1 ${r},${r}v${barH - 2 * r}a${r},${r} 0 0 1 ${-r},${r}` +
      `h${-Math.max(w - r, 0)}z`;
  };

  return (
    <figure className="chart">
      <figcaption className="chart-head">
        <span className="chart-title">{title}</span>
        {series.length >= 2 && (
          <span className="legend">
            {series.map((s, i) => (
              <span key={s.id} className="legend-item">
                <span className="swatch" style={{ background: `var(--series-${(i % 3) + 1})` }} />{s.label}
              </span>
            ))}
          </span>
        )}
        <button type="button" className="link small" onClick={() => setView(view === "chart" ? "table" : "chart")}>
          {view === "chart" ? "Table view" : "Chart view"}
        </button>
      </figcaption>
      {view === "table" ? (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th />{series.map((s) => <th key={s.id}>{s.label} [{unit}]</th>)}</tr></thead>
            <tbody>{categories.map((c, ci) => (
              <tr key={c}><td>{c}</td>{series.map((s) => <td key={s.id} className="num">{fmt(s.values[ci], 4)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      ) : (
        <div className="chart-plot">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={labelW + sx(t)} x2={labelW + sx(t)} y1={4} y2={H - 24} className="grid" />
                <text x={labelW + sx(t)} y={H - 8} className="tick" textAnchor="middle">{fmt(t, 3)}</text>
              </g>
            ))}
            <line x1={labelW} x2={labelW} y1={4} y2={H - 24} className="axis" />
            {categories.map((c, ci) => {
              const gy = 8 + ci * (groupH + groupPad);
              return (
                <g key={c}>
                  <text x={labelW - 8} y={gy + groupH / 2} className="cat-label" textAnchor="end"
                    dominantBaseline="middle">{c}</text>
                  {series.map((s, si) => {
                    const v = s.values[ci];
                    if (v === null || v === undefined) return null;
                    const y = gy + si * (barH + gap);
                    const w = sx(Math.max(v, 0));
                    const active = hover?.c === ci && hover?.s === si;
                    return (
                      <g key={s.id} tabIndex={0} onPointerEnter={() => setHover({ c: ci, s: si })}
                        onPointerLeave={() => setHover(null)} onFocus={() => setHover({ c: ci, s: si })}
                        onBlur={() => setHover(null)}>
                        <path d={bar(labelW, y, w)} fill={`var(--series-${(si % 3) + 1})`}
                          opacity={hover && !active ? 0.55 : 1} />
                        <rect x={labelW} y={y - 1} width={plotW + 40} height={barH + 2} fill="transparent" />
                        <text x={labelW + w + 6} y={y + barH / 2} className="value-label" dominantBaseline="middle">
                          {fmt(v, 3)}
                        </text>
                        {active && <title>{`${c} · ${s.label}: ${fmt(v, 5)} ${unit}`}</title>}
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
          {hover && (
            <div className="tooltip static" role="status">
              <div className="tooltip-title">{categories[hover.c]}</div>
              <div className="tooltip-row"><span className="swatch"
                style={{ background: `var(--series-${(hover.s % 3) + 1})` }} />
                <span>{series[hover.s].label}</span><span className="num">
                  {fmt(series[hover.s].values[hover.c], 5)} {unit}</span></div>
            </div>
          )}
        </div>
      )}
    </figure>
  );
}

// ------------------------------------------------------------------ flow diagram
export interface FlowNode {
  id: string;
  name: string;
  type: string;
  status?: "closed" | "open" | "incomplete";
}

export interface FlowEdge {
  id: string;
  name: string;
  source: string;
  target: string;
  flow: number | null;
  role: string;
}

const SOURCE_TYPES = new Set(["receipt", "utility"]);
const FLOW_NODE_W = 132;
const FLOW_GAP = 56;
const FLOW_NAME_MAX = 15; // characters that fit beside the status dot at the node font size
const OUT_ROLES = new Set(["fuel", "flare", "loss"]);

export function FlowDiagram({ nodes, edges, unit = "kg/h" }: { nodes: FlowNode[]; edges: FlowEdge[]; unit?: string }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [hover, setHover] = useState<string | null>(null);
  const layout = useMemo(() => {
    const depth: Record<string, number> = {};
    for (const n of nodes) if (SOURCE_TYPES.has(n.type)) depth[n.id] = 0;
    for (let iter = 0; iter < nodes.length; iter++) {
      let changed = false;
      for (const e of edges) {
        if (depth[e.source] === undefined) continue;
        const d = depth[e.source] + 1;
        if (depth[e.target] === undefined || (d > depth[e.target] && d <= nodes.length)) {
          if (depth[e.target] !== d) {
            depth[e.target] = d;
            changed = true;
          }
        }
      }
      if (!changed) break;
    }
    for (const n of nodes) if (depth[n.id] === undefined) depth[n.id] = 0;
    const cols: Record<number, FlowNode[]> = {};
    for (const n of nodes) (cols[depth[n.id]] ??= []).push(n);
    const ncol = Math.max(...Object.keys(cols).map(Number)) + 1;
    const maxRows = Math.max(...Object.values(cols).map((c) => c.length));
    // Columns never closer than node width + a gap wide enough for the connecting curves; wide networks
    // scroll horizontally at native scale instead of shrinking text or overlapping nodes.
    const colW = Math.max(FLOW_NODE_W + FLOW_GAP, (W - 20 - FLOW_NODE_W) / Math.max(ncol - 1, 1));
    const rowH = 58;
    const pos: Record<string, { x: number; y: number }> = {};
    Object.entries(cols).forEach(([c, list]) => {
      list.forEach((n, r) => {
        pos[n.id] = { x: 10 + Number(c) * colW, y: 20 + r * rowH + ((maxRows - list.length) * rowH) / 2 };
      });
    });
    return { pos, H: maxRows * rowH + 40, W: Math.max(W, 20 + (ncol - 1) * colW + FLOW_NODE_W) };
  }, [nodes, edges]);
  const maxFlow = Math.max(1, ...edges.map((e) => e.flow ?? 0));
  const width = (f: number | null) => (f === null ? 1.5 : 1.5 + 12 * Math.sqrt(f / maxFlow));
  const nodeW = FLOW_NODE_W;
  const nodeH = 34;
  const tone = { closed: "good", open: "warning", incomplete: "neutral" } as const;
  const icon = { closed: "✓", open: "!", incomplete: "?" } as const;

  return (
    <figure className="chart">
      <figcaption className="chart-head">
        <span className="chart-title">Material flow</span>
        <span className="legend">
          <span className="legend-item"><span className="swatch" style={{ background: "var(--series-1)" }} />feed / product</span>
          <span className="legend-item"><span className="swatch" style={{ background: "var(--series-2)" }} />fuel / flare / loss</span>
          <span className="legend-item"><span className="swatch" style={{ background: "var(--neutral-flow)" }} />internal</span>
          <span className="legend-item">dashed = unmeasured</span>
        </span>
        <button type="button" className="link small" onClick={() => setView(view === "chart" ? "table" : "chart")}>
          {view === "chart" ? "Table view" : "Chart view"}
        </button>
      </figcaption>
      {view === "table" ? (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Stream</th><th>From</th><th>To</th><th>Role</th><th>Flow [{unit}]</th></tr></thead>
            <tbody>{edges.map((e) => (
              <tr key={e.id}><td>{e.name}</td><td>{e.source}</td><td>{e.target}</td><td>{e.role}</td>
                <td className="num">{e.flow === null ? "unmeasured" : fmt(e.flow, 6)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      ) : (
        <div className="chart-plot flow-scroll">
          <svg viewBox={`0 0 ${layout.W} ${layout.H}`} style={{ minWidth: layout.W > W ? `${Math.round(layout.W * 0.8)}px` : undefined }}
            role="img" aria-label="refinery material flow diagram">
            {edges.map((e) => {
              const a = layout.pos[e.source];
              const b = layout.pos[e.target];
              if (!a || !b) return null;
              const x1 = a.x + nodeW;
              const y1 = a.y + nodeH / 2;
              const x2 = b.x;
              const y2 = b.y + nodeH / 2;
              const mx = (x1 + x2) / 2;
              const color = OUT_ROLES.has(e.role) ? "var(--series-2)"
                : e.role === "feed" || e.role === "product" ? "var(--series-1)" : "var(--neutral-flow)";
              return (
                <path key={e.id} d={`M${x1},${y1}C${mx},${y1} ${mx},${y2} ${x2},${y2}`} fill="none" stroke={color}
                  strokeWidth={width(e.flow)} strokeOpacity={hover && hover !== e.id ? 0.35 : 0.85}
                  strokeDasharray={e.flow === null ? "6 4" : undefined} strokeLinecap="round"
                  onPointerEnter={() => setHover(e.id)} onPointerLeave={() => setHover(null)}>
                  <title>{`${e.name}: ${e.flow === null ? "unmeasured" : `${fmt(e.flow, 6)} ${unit}`} (${e.role})`}</title>
                </path>
              );
            })}
            {nodes.map((n) => {
              const p = layout.pos[n.id];
              return (
                <g key={n.id} transform={`translate(${p.x},${p.y})`}>
                  <rect width={nodeW} height={nodeH} rx={6} className={`flow-node flow-${n.type}`} />
                  <text x={8} y={14} className="flow-name">
                    {n.name.length > FLOW_NAME_MAX ? `${n.name.slice(0, FLOW_NAME_MAX - 1)}…` : n.name}</text>
                  <title>{n.name}</title>
                  <text x={8} y={27} className="flow-type">{n.type}</text>
                  {n.status && (
                    <g>
                      <circle cx={nodeW - 10} cy={10} r={7} className={`status-dot status-${tone[n.status]}`} />
                      <text x={nodeW - 10} y={10} className="status-glyph" textAnchor="middle" dominantBaseline="central">
                        {icon[n.status]}
                      </text>
                      <title>{`${n.name}: balance ${n.status}`}</title>
                    </g>
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </figure>
  );
}
