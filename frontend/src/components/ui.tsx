// Small presentational building blocks shared by all pages.

import { Component, useState, type ErrorInfo, type ReactNode } from "react";
import type { ConfidenceLabel, Issue, Quality, ResultStatus, Severity, SpecStatus } from "../api/types";

export function Card({ title, actions, children, className = "" }:
  { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h2>{title}</h2>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

// Status colours never carry meaning alone: every badge has an icon glyph and a text label.
const STATUS_ICON: Record<string, string> = { good: "✓", warning: "!", serious: "▲", critical: "✕", neutral: "•" };

export function StatusBadge({ tone, label, title }: {
  tone: "good" | "warning" | "serious" | "critical" | "neutral"; label: string; title?: string;
}) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      <span aria-hidden="true" className="badge-icon">{STATUS_ICON[tone]}</span>
      {label}
    </span>
  );
}

const CONF_TONE: Record<ConfidenceLabel, "good" | "warning" | "serious" | "critical"> = {
  high: "good", medium: "warning", low: "serious", unreliable: "critical",
};

export function ConfidenceBadge({ value }: { value: ConfidenceLabel }) {
  return <StatusBadge tone={CONF_TONE[value] ?? "neutral"} label={value} title={`confidence: ${value}`} />;
}

export function QualityTag({ value }: { value: Quality }) {
  return <span className={`tag tag-${value}`} title="data quality (origin)">{value}</span>;
}

const RESULT_TONE: Record<ResultStatus, "good" | "warning" | "serious" | "critical" | "neutral"> = {
  calculated: "good", measured: "good", range: "warning", missing: "serious", not_blendable: "neutral",
  error: "critical",
};

export function ResultStatusBadge({ value }: { value: ResultStatus }) {
  return <StatusBadge tone={RESULT_TONE[value]} label={value.replace("_", " ")} />;
}

const SPEC_TONE: Record<SpecStatus, "good" | "warning" | "critical" | "neutral"> = {
  pass: "good", marginal: "warning", fail: "critical", unknown: "neutral",
};

export function SpecBadge({ value }: { value: SpecStatus }) {
  return <StatusBadge tone={SPEC_TONE[value]} label={value} />;
}

const SEV_TONE: Record<Severity, "neutral" | "warning" | "serious" | "critical"> = {
  info: "neutral", warning: "warning", error: "serious", critical: "critical",
};

export function IssueList({ issues, empty }: { issues: Issue[]; empty?: string }) {
  if (!issues.length) return <p className="muted">{empty ?? "No issues."}</p>;
  const order: Severity[] = ["critical", "error", "warning", "info"];
  const sorted = [...issues].sort((a, b) => order.indexOf(a.severity) - order.indexOf(b.severity));
  return (
    <ul className="issue-list">
      {sorted.map((i, k) => (
        <li key={`${i.code}-${k}`} className={`issue issue-${i.severity}`}>
          <StatusBadge tone={SEV_TONE[i.severity]} label={i.severity} />
          <span className="issue-msg">{i.message}</span>
          <code className="issue-code">{i.code}</code>
        </li>
      ))}
    </ul>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }:
  { tabs: { id: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={t.id === value} className={t.id === value ? "tab active" : "tab"}
          onClick={() => onChange(t.id)} type="button">
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function JsonView({ data, maxHeight = 420 }: { data: unknown; maxHeight?: number }) {
  return <pre className="json" style={{ maxHeight }}>{JSON.stringify(data, null, 2)}</pre>;
}

export function Collapsible({ title, children, defaultOpen = false }:
  { title: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="collapsible">
      <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "▾" : "▸"} {title}
      </button>
      {open && <div className="collapsible-body">{children}</div>}
    </div>
  );
}

export function Spinner({ label = "Working…" }: { label?: string }) {
  return <span className="spinner" role="status" aria-live="polite">{label}</span>;
}

interface EBState { error: Error | null }

export class ErrorBoundary extends Component<{ children: ReactNode }, EBState> {
  state: EBState = { error: null };

  static getDerivedStateFromError(error: Error): EBState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("UI error", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="card error-boundary" role="alert">
          <h2>Something went wrong in this view</h2>
          <p className="muted">{this.state.error.message}</p>
          <button type="button" onClick={() => this.setState({ error: null })}>Try again</button>
        </div>
      );
    }
    return this.props.children;
  }
}

export function Modal({ title, onClose, children, wide = false }:
  { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className={wide ? "modal wide" : "modal"} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}
        onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
        <header className="card-head"><h2>{title}</h2>
          <button type="button" className="link" onClick={onClose} aria-label="close dialog">✕</button></header>
        <div className="card-body">{children}</div>
      </div>
    </div>
  );
}
