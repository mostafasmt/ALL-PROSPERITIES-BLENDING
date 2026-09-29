import { Card, Field } from "../components/ui";
import { LOCALES, t } from "../i18n";
import { unitLabel } from "../lib/units";
import { useApp } from "../state/AppContext";

const LABELS: Record<string, string> = {
  temperature: "Temperature", pressure: "Pressure", density: "Density", kinematic_viscosity: "Kinematic viscosity",
  dynamic_viscosity: "Dynamic viscosity", specific_energy: "Heating value / specific energy",
  mass_concentration: "Mass concentration (salt, gum)", specific_heat: "Specific heat", thermal_conductivity: "Thermal conductivity",
  surface_tension: "Surface tension", molar_mass: "Molar mass", mass_fraction: "Mass fraction (elements, metals)",
  volumetric_energy: "Volumetric energy",
};

export default function Settings() {
  const { prefs, setPrefs, units } = useApp();
  return (
    <div className="page">
      <h1>{t("nav.settings")}</h1>
      <div className="grid-2">
        <Card title="Display units">
          <p className="muted small">Calculations always run in canonical SI-based units; these choices affect display only.</p>
          <div className="form-grid">
            {Object.keys(LABELS).filter((d) => units[d]).map((d) => (
              <Field key={d} label={LABELS[d]}>
                <select value={prefs.units[d] ?? units[d].reference_unit} onChange={(e) => setPrefs({ units: { [d]: e.target.value } })}>
                  {units[d].units.map((u) => <option key={u.unit} value={u.unit}>{unitLabel(u.unit) || u.unit}</option>)}
                </select>
              </Field>
            ))}
          </div>
        </Card>
        <Card title="Appearance, language & identity">
          <Field label="Theme"><select value={prefs.theme} onChange={(e) => setPrefs({ theme: e.target.value as typeof prefs.theme })}>
            <option value="system">follow system</option><option value="light">light</option><option value="dark">dark</option></select></Field>
          <Field label="Language"><select value={prefs.locale} onChange={(e) => setPrefs({ locale: e.target.value })}>
            {LOCALES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}</select></Field>
          <Field label="Your name (recorded in the audit log)" hint="Phase 1 is single-tenant; authentication is on the roadmap.">
            <input value={prefs.actor} onChange={(e) => setPrefs({ actor: e.target.value })} /></Field>
        </Card>
      </div>
    </div>
  );
}
