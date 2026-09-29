import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { AuditEventDTO, CalcSummary } from "../api/types";
import { Card, EmptyState, JsonView, StatusBadge, Tabs } from "../components/ui";
import { t } from "../i18n";
import { fmt, fmtDate } from "../lib/format";
import { useApp } from "../state/AppContext";

interface Rerun { reproducible: boolean; difference_count: number; differences: string[]; input_hash_verified: boolean;
  engine_version_original: string; engine_version_now: string }

export default function History() {
  const { project, handleError } = useApp();
  const [tab, setTab] = useState<"calcs" | "audit">("calcs");
  const [calcs, setCalcs] = useState<CalcSummary[]>([]);
  const [audit, setAudit] = useState<AuditEventDTO[]>([]);
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [rerun, setRerun] = useState<Rerun | null>(null);
  const load = useCallback(async () => {
    try {
      const q = project ? `project_id=${project.id}&` : "";
      setCalcs(await api.get<CalcSummary[]>(`/calculations?${q}limit=200`));
      setAudit(await api.get<AuditEventDTO[]>(`/audit?${q}limit=300`));
    } catch (e) {
      handleError(e);
    }
  }, [project, handleError]);
  useEffect(() => { void load(); }, [load]);

  const open = async (id: string) => {
    try {
      setDetail(await api.get(`/calculations/${id}`));
      setRerun(null);
    } catch (e) {
      handleError(e);
    }
  };
  const doRerun = async (id: string) => {
    try {
      setRerun(await api.post<Rerun>(`/calculations/${id}/rerun`));
    } catch (e) {
      handleError(e);
    }
  };
  return (
    <div className="page">
      <h1>{t("nav.history")}</h1>
      <p className="muted">Every calculation is stored with its complete, self-contained input (materials inlined), a SHA-256
        hash and the engine version, so it can be re-executed and verified bit-for-bit. The audit log is append-only.</p>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "calcs", label: `Calculations (${calcs.length})` },
        { id: "audit", label: `Audit log (${audit.length})` }]} />
      {tab === "calcs" ? (
        <div className="split wide-left">
          <Card title="Calculations" actions={<button type="button" className="secondary" onClick={load}>Refresh</button>}>
            {calcs.length ? (
              <table className="data">
                <thead><tr><th>When</th><th>Kind</th><th>Status</th><th className="num">ms</th><th>Who</th><th /></tr></thead>
                <tbody>{calcs.map((c) => (
                  <tr key={c.id} className={detail && (detail as { id?: string }).id === c.id ? "selected" : undefined}>
                    <td>{fmtDate(c.created_at)}</td><td>{c.kind}</td>
                    <td><StatusBadge tone={c.status === "ok" ? "good" : "critical"} label={c.status} /></td>
                    <td className="num">{fmt(c.duration_ms, 3)}</td><td>{c.actor}</td>
                    <td><button type="button" className="link" onClick={() => open(c.id)}>open</button></td>
                  </tr>))}</tbody>
              </table>
            ) : <EmptyState title="No calculations recorded" />}
          </Card>
          <Card title="Record">
            {detail ? (
              <>
                <p><code>{String(detail.id)}</code> · hash <code>{String(detail.input_hash).slice(0, 24)}…</code> · engine {String(detail.engine_version)}</p>
                {detail.status === "ok" && <button type="button" onClick={() => doRerun(String(detail.id))}>Re-run & verify reproducibility</button>}
                {rerun && (
                  <p><StatusBadge tone={rerun.reproducible ? "good" : "critical"}
                    label={rerun.reproducible ? "reproduced exactly" : `${rerun.difference_count} differences`} />
                    {" "}input hash {rerun.input_hash_verified ? "verified" : "MISMATCH"} · engine {rerun.engine_version_original} → {rerun.engine_version_now}
                  </p>
                )}
                {rerun && rerun.differences.length > 0 && <JsonView data={rerun.differences} maxHeight={180} />}
                {detail.error ? <p className="notice">{String(detail.error)}</p> : null}
                <h4>Input</h4><JsonView data={detail.input} maxHeight={260} />
                <h4>Result</h4><JsonView data={detail.result} maxHeight={320} />
              </>
            ) : <EmptyState title="Select a calculation" />}
          </Card>
        </div>
      ) : (
        <Card title="Audit log">
          <table className="data">
            <thead><tr><th>When</th><th>Who</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
            <tbody>{audit.map((e) => (
              <tr key={e.id}><td>{fmtDate(e.ts)}</td><td>{e.actor}</td><td>{e.action}</td>
                <td>{e.entity_type}: {e.entity_id}</td>
                <td className="small muted">{Object.entries(e.details).filter(([k]) => k !== "snapshot")
                  .map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join("; ").slice(0, 200)}</td></tr>
            ))}</tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
