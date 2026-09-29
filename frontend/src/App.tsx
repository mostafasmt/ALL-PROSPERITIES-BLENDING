import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { ErrorBoundary, IssueList, Spinner } from "./components/ui";
import { t } from "./i18n";
import { fmtDate } from "./lib/format";
import { useApp } from "./state/AppContext";

const ROUTES: { path: string; key: string; icon: string; page: ComponentType }[] = [
  { path: "dashboard", key: "nav.dashboard", icon: "◧", page: lazy(() => import("./pages/Dashboard")) },
  { path: "materials", key: "nav.materials", icon: "▤", page: lazy(() => import("./pages/Materials")) },
  { path: "blend", key: "nav.blend", icon: "⊕", page: lazy(() => import("./pages/Blend")) },
  { path: "optimize", key: "nav.optimize", icon: "⌖", page: lazy(() => import("./pages/Optimize")) },
  { path: "distillation", key: "nav.distillation", icon: "⫶", page: lazy(() => import("./pages/Distillation")) },
  { path: "reactions", key: "nav.reactions", icon: "⇌", page: lazy(() => import("./pages/Reactions")) },
  { path: "thermo", key: "nav.thermo", icon: "∿", page: lazy(() => import("./pages/Thermo")) },
  { path: "refinery", key: "nav.refinery", icon: "⧉", page: lazy(() => import("./pages/Refinery")) },
  { path: "history", key: "nav.history", icon: "↺", page: lazy(() => import("./pages/History")) },
  { path: "settings", key: "nav.settings", icon: "⚙", page: lazy(() => import("./pages/Settings")) },
  { path: "help", key: "nav.help", icon: "?", page: lazy(() => import("./pages/Help")) },
];

function useHashRoute(): string {
  const read = () => window.location.hash.replace(/^#\/?/, "").split("?")[0] || "dashboard";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export default function App() {
  const { ready, loadError, project, issues, toasts, dismiss } = useApp();
  const route = useHashRoute();
  const [drawer, setDrawer] = useState(false);
  const current = ROUTES.find((r) => r.path === route) ?? ROUTES[0];
  const Page = current.page;
  const warnCount = issues?.issues.filter((i) => i.severity !== "info").length ?? 0;

  return (
    <div className="shell">
      <a className="skip" href="#main">Skip to content</a>
      <aside className="sidebar">
        <div className="brand"><span className="logo" aria-hidden="true">APB</span>
          <div><div className="brand-title">{t("app.title")}</div><div className="brand-sub">{t("app.subtitle")}</div></div></div>
        <nav aria-label="main">
          {ROUTES.map((r) => (
            <a key={r.path} href={`#/${r.path}`} className={r.path === current.path ? "nav-item active" : "nav-item"}
              aria-current={r.path === current.path ? "page" : undefined}>
              <span className="nav-icon" aria-hidden="true">{r.icon}</span>{t(r.key)}
            </a>
          ))}
        </nav>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <div className="project-name">{project ? <>Project: <strong>{project.name}</strong></> : "No project selected"}</div>
          <button type="button" className={warnCount ? "issues-btn has" : "issues-btn"} onClick={() => setDrawer(!drawer)}
            aria-expanded={drawer} aria-controls="issues-drawer">
            {t("issues.title")} {warnCount > 0 && <span className="count">{warnCount}</span>}
          </button>
        </header>
        <main id="main" tabIndex={-1}>
          {loadError ? (
            <div className="card error-boundary" role="alert"><h2>Cannot load reference data</h2><p>{loadError}</p>
              <p className="muted">Start the backend: <code>uvicorn apb_server.main:app --port 8000</code></p></div>
          ) : !ready ? <Spinner label={t("common.loading")} /> : (
            <ErrorBoundary key={current.path}>
              <Suspense fallback={<Spinner label={t("common.loading")} />}><Page /></Suspense>
            </ErrorBoundary>
          )}
        </main>
      </div>
      {drawer && (
        <aside id="issues-drawer" className="drawer" aria-label={t("issues.title")}>
          <header className="card-head"><h2>{t("issues.title")}</h2>
            <button type="button" className="link" onClick={() => setDrawer(false)} aria-label="close">✕</button></header>
          {issues ? <><p className="muted small">{issues.source} · {fmtDate(issues.at)}</p><IssueList issues={issues.issues} /></>
            : <p className="muted">{t("issues.none")}</p>}
        </aside>
      )}
      <div className="toasts" aria-live="polite">
        {toasts.map((x) => (
          <div key={x.id} className={`toast toast-${x.kind}`} role={x.kind === "error" ? "alert" : "status"}>
            <span>{x.text}</span><button type="button" className="link" onClick={() => dismiss(x.id)} aria-label="dismiss">✕</button>
          </div>
        ))}
      </div>
    </div>
  );
}
