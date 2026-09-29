// Add any pure compound from the compound database (chemicals/thermo, ~70 000 compounds) to the catalog.
// Properties come with their data source and are labelled reference / correlated accordingly.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { catalogApi, type CompoundHit } from "../../api/catalog";
import { useDebounced } from "../../components/CatalogPicker";
import { Modal, Spinner } from "../../components/ui";
import { fmt } from "../../lib/format";
import { useApp } from "../../state/AppContext";

export function CompoundDialog({ onClose, onAdded }: { onClose: () => void; onAdded: (id: string) => void }) {
  const { handleError, notify } = useApp();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const q = useDebounced(text.trim(), 350);
  const { data, isFetching, error } = useQuery({ queryKey: ["compounds", q], queryFn: () => catalogApi.compounds(q),
    enabled: q.length >= 2, staleTime: 300_000 });
  const add = async (h: CompoundHit, liquefied: boolean) => {
    setBusy(h.cas + liquefied);
    try {
      const e = await catalogApi.addCompound(h.cas, liquefied);
      notify(e.origin === "compound_db" ? `Added “${e.name}” (${e.property_count} properties)` : `“${e.name}” is already in the catalog`, "success");
      onAdded(e.id);
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(null);
    }
  };
  return (
    <Modal title="Add a pure compound" onClose={onClose} wide>
      <input type="search" autoFocus value={text} onChange={(e) => setText(e.target.value)}
        placeholder="Name, synonym, CAS number or formula (e.g. sulfolane, 110-54-3, C7H8)" aria-label="search compounds" />
      <p className="small muted">The first search loads the compound index (a few seconds). Properties the database does
        not hold stay missing - they can be estimated or entered later.</p>
      {isFetching && <Spinner label="Searching the compound database…" />}
      {error ? <p className="notice">{String((error as Error).message)}</p> : null}
      {data && !data.length && !isFetching && <p className="muted">No compound matches “{q}”.</p>}
      {data && data.length > 0 && (
        <table className="data compact">
          <thead><tr><th>Name</th><th>Formula</th><th>CAS</th><th className="num">MW</th><th /></tr></thead>
          <tbody>{data.map((h) => (
            <tr key={h.cas}>
              <td><span className="strong">{h.name}</span>{h.synonyms.length > 0 && <div className="muted small">{h.synonyms.slice(0, 3).join(", ")}</div>}</td>
              <td>{h.formula}</td><td>{h.cas}</td><td className="num">{fmt(h.mw, 5)}</td>
              <td className="row">
                <button type="button" disabled={!!busy} onClick={() => add(h, false)}>{busy === h.cas + "false" ? <Spinner /> : "Add"}</button>
                <button type="button" className="secondary" disabled={!!busy} title="saturated liquid at 15 °C (e.g. liquefied gases)"
                  onClick={() => add(h, true)}>{busy === h.cas + "true" ? <Spinner /> : "Add as liquefied"}</button>
              </td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </Modal>
  );
}
