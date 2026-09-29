import {
  Beaker, BookOpen, Crosshair, Factory, FlaskConical, HelpCircle, History, LayoutDashboard, Library,
  Settings, Thermometer, Waves, type LucideIcon,
} from "lucide-react";
import { lazy, Suspense, useState, type ComponentType } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router";
import { ErrorBoundary, IssueList, Spinner } from "./components/ui";
import { t } from "./i18n";
import { fmtDate } from "./lib/format";
import { useApp } from "./state/AppContext";

const ROUTES: { path: string; key: string; icon: LucideIcon; page: ComponentType }[] = [
  { path: "dashboard", key: "nav.dashboard", icon: LayoutDashboard, page: lazy(() => import("./pages/Dashboard")) },
  { path: "catalog", key: "nav.catalog", icon: Library, page: lazy(() => import("./pages/Catalog")) },
  { path: "materials", key: "nav.materials", icon: BookOpen, page: lazy(() => import("./pages/Materials")) },
  { path: "blend", key: "nav.blend", icon: Beaker, page: lazy(() => import("./pages/Blend")) },
  { path: "optimize", key: "nav.optimize", icon: Crosshair, page: lazy(() => import("./pages/Optimize")) },
  { path: "distillation", key: "nav.distillation", icon: Waves, page: lazy(() => import("./pages/Distillation")) },
  { path: "reactions", key: "nav.reactions", icon: FlaskConical, page: lazy(() => import("./pages/Reactions")) },
  { path: "thermo", key: "nav.thermo", icon: Thermometer, page: lazy(() => import("./pages/Thermo")) },
  { path: "refinery", key: "nav.refinery", icon: Factory, page: lazy(() => import("./pages/Refinery")) },
  { path: "history", key: "nav.history", icon: History, page: lazy(() => import("./pages/History")) },
  { path: "settings", key: "nav.settings", icon: Settings, page: lazy(() => import("./pages/Settings")) },
  { path: "help", key: "nav.help", icon: HelpCircle, page: lazy(() => import("./pages/Help")) },
];

export default function App() {
  const { ready, loadError, project, issues, toasts, dismiss } = useApp();
  const { pathname } = useLocation();
  const [drawer, setDrawer] = useState(false);
  const current = ROUTES.find((r) => pathname === `/${r.path}`) ?? ROUTES[0];
  const warnCount = issues?.issues.filter((i) => i.severity !== "info").length ?? 0;

  return (
    <div className="shell">
      <a className="skip" href="#main">Skip to content</a>
      <aside className="sidebar">
        <div className="brand"><span className="logo" aria-hidden="true">APB</span>
          <div><div className="brand-title">{t("app.title")}</div><div className="brand-sub">{t("app.subtitle")}</div></div></div>
        <nav aria-label="main">
          {ROUTES.map((r) => (
            <NavLink key={r.path} to={`/${r.path}`} className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}>
              <span className="nav-icon" aria-hidden="true"><r.icon size={16} strokeWidth={1.75} /></span>{t(r.key)}
            </NavLink>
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
              <Suspense fallback={<Spinner label={t("common.loading")} />}>
                <Routes>
                  {ROUTES.map((r) => <Route key={r.path} path={`/${r.path}`} element={<r.page />} />)}
                  <Route path="*" element={<Navigate to="/dashboard" replace />} />
                </Routes>
              </Suspense>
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
