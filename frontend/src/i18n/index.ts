// Language-ready internationalisation: add a dictionary per locale; missing keys fall back to English.

import { en } from "./en";

export type Dict = Record<string, string>;
const DICTS: Record<string, Dict> = { en };
export const LOCALES: { code: string; label: string }[] = [{ code: "en", label: "English" }];

let current = "en";

export function setLocale(code: string): void {
  current = DICTS[code] ? code : "en";
  document.documentElement.lang = current;
}

export function t(key: string, vars?: Record<string, string | number>): string {
  let s = DICTS[current]?.[key] ?? en[key] ?? key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, String(v));
  return s;
}
