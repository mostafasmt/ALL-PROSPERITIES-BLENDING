// Property completeness indicator: how much of what an engineer needs for this kind of material is known,
// correlated, estimated, unreliable or missing. Status is always shown with an icon and a word, never colour alone.

import type { CompletenessReportDTO, CompletenessRow, CompletenessStatus, CompletenessSummary } from "../api/catalog";
import { COMPLETENESS_STATUSES, humanize } from "../api/catalog";
import { useApp } from "../state/AppContext";
import { StatusBadge } from "./ui";

export const STATUS_TONE: Record<CompletenessStatus, "good" | "neutral" | "warning" | "serious" | "critical"> = {
  known: "good", correlated: "neutral", estimated: "warning", unreliable: "serious", missing: "critical",
};

export const STATUS_HELP: Record<CompletenessStatus, string> = {
  known: "measured or reference data",
  correlated: "calculated or correlated from other data",
  estimated: "estimated, assumed or generic typical value",
  unreliable: "value flagged as unreliable",
  missing: "no value",
};

export function StatusChip({ status }: { status: CompletenessStatus }) {
  return <StatusBadge tone={STATUS_TONE[status]} label={status} title={STATUS_HELP[status]} />;
}

/** Compact meter: required properties met (bar + number), readiness, and counts by status. */
type MeterInput = Omit<CompletenessSummary, "profile"> & { profile: string | { id: string; label: string } };

export function CompletenessMeter({ summary, compact = false }: { summary: MeterInput; compact?: boolean }) {
  const { score, ready, counts, missing_required: missing, estimated_required: estimated } = summary;
  const label = ready ? (estimated.length ? "ready (estimates)" : "ready") : "incomplete";
  const tone = ready ? (estimated.length ? "warning" : "good") : "critical";
  const title = [
    `${score} % of required properties available (profile: ${typeof summary.profile === "string"
      ? humanize(summary.profile) : summary.profile.label})`,
    missing.length ? `missing: ${missing.map(humanize).join(", ")}` : "",
    estimated.length ? `estimated only: ${estimated.map(humanize).join(", ")}` : "",
  ].filter(Boolean).join("\n");
  return (
    <div className={compact ? "completeness compact" : "completeness"} title={title}>
      <div className="completeness-bar" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={score}
        aria-label={`completeness ${score} %`}>
        <span className={`completeness-fill tone-${tone}`} style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
      </div>
      <span className="completeness-score">{Math.round(score)} %</span>
      <StatusBadge tone={tone} label={label} />
      {!compact && (
        <span className="completeness-counts">
          {COMPLETENESS_STATUSES.filter((s) => counts[s] > 0).map((s) => (
            <span key={s} className="muted small">{counts[s]} {s}</span>
          ))}
        </span>
      )}
    </div>
  );
}

const LEVEL_ORDER = { required: 0, recommended: 1, other: 2 };

export function CompletenessTable({ report, showOther = false }: { report: CompletenessReportDTO; showOther?: boolean }) {
  const { propertyById } = useApp();
  const rows = [...report.rows].filter((r) => showOther || r.level !== "other")
    .sort((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level]);
  const name = (r: CompletenessRow) => (r.property_id === "distillation" ? "Distillation curve"
    : propertyById[r.property_id]?.name ?? humanize(r.property_id));
  return (
    <div>
      <p className="small muted">Profile <strong>{report.profile.label}</strong>: {report.required_met} of{" "}
        {report.required_total} required properties available.</p>
      <table className="data compact">
        <thead><tr><th>Property</th><th>Need</th><th>Status</th><th>Detail</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.level}-${r.requirement}`}>
              <td>{name(r)}{r.alternatives.length > 1 && r.property_id !== r.requirement
                ? <span className="muted small"> (for {humanize(r.requirement)})</span> : null}</td>
              <td className="small">{r.level}</td>
              <td><StatusChip status={r.status} /></td>
              <td className="small muted">{[r.quality, r.confidence && `confidence ${r.confidence}`, r.curve_type]
                .filter(Boolean).join(" · ") || (r.alternatives.length > 1 ? `any of: ${r.alternatives.map(humanize).join(", ")}` : "")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
