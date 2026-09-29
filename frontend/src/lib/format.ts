// Number formatting for engineering tables: significant figures, no false precision.

export function fmt(value: number | null | undefined, sig = 5): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (!Number.isFinite(value)) return value > 0 ? "∞" : "−∞";
  if (value === 0) return "0";
  const abs = Math.abs(value);
  if (abs >= 1e6 || abs < 1e-4) return value.toExponential(Math.max(sig - 2, 1)).replace("e+", "e");
  const s = value.toPrecision(sig);
  // drop trailing zeros of the decimal part (keep integers intact)
  return s.includes(".") && !s.includes("e") ? s.replace(/\.?0+$/, "") : s;
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)} %`;
}

/** Uncertainty with 2 significant figures, as recommended by the GUM. */
export function fmtUnc(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (value === 0) return "0";
  return fmt(value, 2);
}

export function fmtDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function kelvinToC(k: number | null | undefined): number | null {
  return k === null || k === undefined ? null : k - 273.15;
}

/** "Nice" axis ticks (1-2-5 steps). */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (min === max) {
    const pad = Math.abs(min) > 0 ? Math.abs(min) * 0.1 : 1;
    min -= pad;
    max += pad;
  }
  const span = max - min;
  const raw = span / Math.max(count, 1);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  const start = Math.floor(min / step) * step;
  const ticks: number[] = [];
  // the last tick is the first one at or above max, so the axis always contains the data
  for (let k = 0; k < 1000; k++) {
    const t = Number((start + k * step).toPrecision(12));
    ticks.push(t);
    if (t >= max - step * 1e-9) break;
  }
  return ticks;
}
