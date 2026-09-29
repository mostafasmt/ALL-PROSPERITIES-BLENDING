// Split a distillation curve into its data-backed part (solid) and extrapolated tails (dashed, same colour).
import type { CurveDTO } from "../api/types";
import type { LineSeries } from "../components/charts";

type Pt = [number, number];

function at(points: Pt[], x: number): number {
  for (let i = 1; i < points.length; i++) {
    const [x0, y0] = points[i - 1];
    const [x1, y1] = points[i];
    if (x <= x1) return x1 === x0 ? y1 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  }
  return points[points.length - 1][1];
}

/** Series for one curve: the supported range solid, tails beyond it dashed in the same colour slot. */
export function curveSeries(curve: CurveDTO, id: string, label: string, colorIndex: number): LineSeries[] {
  const pts = [...curve.points].sort((a, b) => a[0] - b[0]) as Pt[];
  const range = curve.supported_range;
  if (!range || pts.length < 2) return [{ id, label, points: pts, colorIndex }];
  const [lo, hi] = range;
  const edge = (x: number): Pt => [x, at(pts, x)];
  const inner = [edge(Math.max(lo, pts[0][0])), ...pts.filter((p) => p[0] > lo && p[0] < hi),
    edge(Math.min(hi, pts[pts.length - 1][0]))];
  const out: LineSeries[] = [{ id, label, points: inner, colorIndex }];
  const tail = pts.filter((p) => p[0] > hi);
  if (tail.length) out.push({ id: `${id}-tail`, label: `${label}: extrapolated`, points: [edge(hi), ...tail], dashed: true, colorIndex });
  const head = pts.filter((p) => p[0] < lo);
  if (head.length) out.push({ id: `${id}-head`, label: `${label}: extrapolated (front)`, points: [...head, edge(lo)], dashed: true, colorIndex });
  return out;
}
