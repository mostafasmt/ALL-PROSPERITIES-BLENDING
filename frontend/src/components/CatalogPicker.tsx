// Search-as-you-type picker over the whole material catalog (used by the blend recipe and mixture composition).

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { catalogApi, type CatalogSummary } from "../api/catalog";
import { CompletenessMeter } from "./completeness";

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const h = setTimeout(() => setV(value), ms);
    return () => clearTimeout(h);
  }, [value, ms]);
  return v;
}

export function CatalogPicker({ onPick, placeholder = "Search the material catalog…", exclude = [], label }: {
  onPick: (e: CatalogSummary) => void; placeholder?: string; exclude?: string[]; label?: string;
}) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const q = useDebounced(text.trim());
  const listId = useId();
  const { data, isFetching } = useQuery({
    queryKey: ["catalog-picker", q],
    queryFn: () => catalogApi.search({ q, limit: 12 }),
    enabled: q.length >= 1,
    staleTime: 30_000,
  });
  const items = (data?.items ?? []).filter((x) => !exclude.includes(x.id));
  const pick = (e: CatalogSummary) => {
    onPick(e);
    setText("");
    setOpen(false);
  };
  return (
    <div className="picker">
      <div className="picker-input">
        <Search size={14} aria-hidden="true" />
        <input type="search" value={text} placeholder={placeholder} aria-label={label ?? placeholder} role="combobox"
          aria-expanded={open && items.length > 0} aria-controls={listId} aria-autocomplete="list"
          onChange={(e) => { setText(e.target.value); setOpen(true); setActive(0); }}
          onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, items.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
            if (e.key === "Enter" && items[active]) { e.preventDefault(); pick(items[active]); }
            if (e.key === "Escape") setOpen(false);
          }} />
      </div>
      {open && q && (
        <ul className="picker-list" id={listId} role="listbox">
          {isFetching && !items.length && <li className="muted small">Searching…</li>}
          {!isFetching && !items.length && <li className="muted small">No catalog entry matches “{q}”.</li>}
          {items.map((e, i) => (
            <li key={e.id} role="option" aria-selected={i === active}>
              <button type="button" className={i === active ? "picker-item active" : "picker-item"}
                onMouseDown={(ev) => ev.preventDefault()} onClick={() => pick(e)}>
                <span className="strong">{e.name}</span>
                <span className="muted small">{[e.category, e.phase, e.product_type, e.formula, e.cas].filter(Boolean)
                  .join(" · ")}</span>
                <CompletenessMeter summary={e.completeness} compact />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
