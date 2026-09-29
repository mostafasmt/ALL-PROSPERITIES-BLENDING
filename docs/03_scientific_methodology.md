# 03 - Scientific methodology

This document states **what is calculated, how, from which reference, and under which assumptions**. The code
is the authoritative implementation: each module's docstring repeats the equations, and each result carries
the method name, equation and reference in its calculation trace. Accuracy evidence is in
[08_validation_report.md](08_validation_report.md).

Notation: T absolute temperature [K] unless stated; SG specific gravity 60/60 °F; ν kinematic viscosity
[mm²/s = cSt]; w, v, x mass, volume and mole fractions; Tb normal boiling point; Kw Watson characterisation
factor.

---

## 1. Data quality, confidence and provenance

### 1.1 Data quality (origin of a number)

| Quality | Meaning | Rank |
|---|---|---|
| measured | laboratory or plant measurement | 0 (best) |
| reference | recognised database (NIST, DIPPR, API TDB, ...) | 1 |
| calculated | exact calculation from measured/reference data | 2 |
| correlated | empirical correlation | 3 |
| estimated | model estimate, extrapolation, or range | 4 |
| assumed | user assumption or placeholder (including all sample data) | 5 (worst) |

Propagation rule: `quality(result) = worst(quality(inputs) ∪ {quality(method)})`, except that measured or
reference inputs processed by an exact method give `calculated`. **A result is never better evidenced than its
weakest input.**

### 1.2 Confidence (how far to trust it)

`high`, `medium`, `low` or `unreliable`. The confidence of a blended property is the minimum of:

1. the property's blending confidence in the catalogue (for example octane by linear volume is LOW because
   octane blends non-linearly);
2. the confidence of the rule used; a user-selected alternative rule with low suitability also doubles the
   method uncertainty;
3. the confidence of each component value;
4. caps for extrapolation, missing data (range → LOW; `missing` → UNRELIABLE) and out-of-range correlations.

### 1.3 Uncertainty

Each value may carry a standard uncertainty *u* (1σ). Results report the expanded uncertainty U = k·u with k = 2
(≈ 95 % for a normal distribution).

* **Linear propagation (GUM, JCGM 100:2008)**: u_y² = Σ(∂y/∂x_i · u_i)² + u_method², with sensitivities by
  central differences. Inputs are assumed uncorrelated.
* **Monte Carlo (GUM Supplement 1, JCGM 101:2008)**: inputs sampled from normal distributions truncated to the
  property's physical limits; the method uncertainty is added as an independent normal error on the output;
  reproducible through a seed; the 2.5/97.5 percentiles give the interval.
* **Method uncertainty**: each property has an allowance for the blending method itself. Where a publication
  reports method accuracy it is used; otherwise it is an **engineering-judgement default** and is labelled as
  such in the result's uncertainty basis.
* **Unknown input uncertainty** is never treated as zero without saying so: the result lists those inputs,
  sets `lower_bound = true`, and the UI shows `≥ U`.

### 1.4 Traceability

Every result contains a `CalculationTrace`: method id and name, reference, equation, inputs (label, value,
unit, quality, material and property ids), parameters, intermediate values (for example sensitivities) and
child traces for derived inputs, so a value can be followed back through nested blends to the original data.

---

## 2. Units

* Canonical units are SI-based, with engineering conventions where they are unambiguous: K, Pa, kg/m³,
  mm²/s, mPa·s, MJ/kg, wt%/vol%/mol%, mg/kg. Values are stored and calculated in canonical units; display
  units are per-user preferences.
* Units carry a dimension vector, a factor and an offset (°C, °F). Offsets apply only to absolute values; an
  uncertainty or temperature difference is converted without the offset.
* **Composition bases are distinct kinds.** wt%, vol% and mol% have the same dimension (dimensionless) but
  different kinds, and the converter refuses to convert between them, because the conversion needs
  densities or molecular weights. Such conversions happen only in the blending-basis layer, which has that
  data.
* Hard limits (physical) reject impossible input; typical limits produce warnings.

---

## 3. Blending

### 3.1 Bases

Recipes on any basis are converted to mass, volume and mole fractions:
w_i = v_i ρ_i / Σ v_j ρ_j,  x_i = (w_i/M_i) / Σ(w_j/M_j). Densities are referred to 15 °C (from density at
any temperature, SG or API; thermal expansion by the ASTM D1250-80 form, §6.4). Molecular weight comes from
measurement, the component database, or Riazi-Daubert from Tb and SG (labelled correlated). If data for a
basis are missing, properties that need that basis are reported with an issue rather than guessed.

### 3.2 Rules

Index rules have the general form **I_blend = Σ f_i I(x_i)** on their basis f, and x_blend = I⁻¹(I_blend).

| Rule | Index / equation | Basis | Reference |
|---|---|---|---|
| Linear | y = Σ f_i y_i | mass, volume or mole | conservation / ideal mixing |
| Composition | wt% by mass, vol% by volume, mol% by mole | matching | conservation of a component |
| Number-average MW | 1/M = Σ w_i/M_i | mass | definition |
| Refutas | VBN = 14.534 ln(ln(ν + 0.8)) + 10.975 | mass | Refutas; ASTM D7152 practice |
| Chevron viscosity | BI = ln ν / ln(1000 ν) | volume | Chevron |
| Arrhenius | ln μ = Σ x_i ln μ_i | mole | Arrhenius (1887); Grunberg-Nissan without interaction |
| RVP | RVP^1.25 | volume | Stewart (1959) / Chevron |
| Flash point (Wickey-Chittenden) | log₁₀ BI = −6.1188 + 2414/(T − 42.6) | volume | Wickey & Chittenden (1963), form per Riazi (2005) |
| Flash point (Hu-Burns) | T^(−1/0.06) | volume | Hu & Burns (1970) |
| Pour point | T^(1/0.08) | volume | Hu & Burns (1970) |
| Cloud point | T^(1/0.05) | volume | Hu & Burns (1970) |
| Refractive index | (n²−1)/(n²+2) | volume | Lorentz-Lorenz |
| Flammability limits | 1/L = Σ y_i/L_i | mole (fuel) | Le Chatelier (1891) |
| Interaction | y = Σ v_i y_i + Σ_{i<j} I_ij v_i v_j | volume | Morris (1975); I_ij from measured 50/50 blends |
| Carbon-weighted | f_a = Σ w_i C_i f_a,i / Σ w_i C_i | mass | definition (aromatic carbon) |

The mathematical domain of each index is enforced (for example Refutas needs ν > 0.2 cSt); a violation is
an error, not a silent clip.

### 3.3 Derived properties (recomputed, never averaged)

| Property | Equation |
|---|---|
| API gravity | API = 141.5/SG − 131.5 (from blended SG) |
| AKI, sensitivity | (RON + MON)/2, RON − MON |
| C/H mass ratio, H/C atomic ratio | from blended C and H wt% |
| Volumetric heating value | HHV(mass) × density |
| D86 points, E70/E100/E150, R250/R350 | read from the blended curve (TBP → D86 conversion) |
| Cetane index | ASTM D4737 procedure A from blended density and D86 T10/T50/T90, only inside its applicability range |
| Watson K | Kw = Tb[°R]^(1/3)/SG from blended curve and SG |
| Dynamic viscosity | μ = ν · ρ(T), density referred to the viscosity temperature |

D86 is withheld when TBP95 > 420 °C (D86 does not apply to crude or residue), and blended D86 end points are
bounded by the component end points.

### 3.4 Temperature consistency

Temperature-dependent properties are blended only at matching temperatures. When a component has two
viscosity measurements, ASTM D341 (Walther: log log(ν + 0.7) = A − B log T) moves it to the requested
temperature; extrapolation outside the measured interval is flagged and widens the uncertainty.

### 3.5 Missing data

If a component lacks a property value:

* if the missing share (on the rule's basis) is ≤ 50 %, the property is computed with the missing component
  at the lower and upper **plausible bounds** of the property, giving a **range** (status `range`, quality
  estimated, confidence LOW);
* otherwise the result is `missing`, because a range spanning most of the plausible interval is not useful;
* the missing components are always named. Values are never renormalised over the components that have data.

### 3.6 Safety-critical and non-blendable properties

Autoignition temperature, fire point, oxidation stability, water separation, and similar properties have no
dependable mixing rule. The engine reports `not_blendable` with guidance to measure. Flash point **is**
blended (index rules), but its confidence is capped and specification checks treat `marginal` as "confirm by
measurement".

### 3.7 Measured overrides

A measured blend value replaces the calculated one (status `measured`). The calculated value is kept for
comparison, and a deviation larger than the combined expanded uncertainty is flagged
(`BLEND.MEASUREMENT_DEVIATION`), which usually means wrong component data or a missing interaction term.

### 3.8 Shrinkage and compatibility

* **Shrinkage (API MPMS 12.3)**: S [% of ideal volume] = 4.86×10⁻⁸ C (100 − C)^0.819 G^2.28, where C is
  the vol% of the light component and G the API difference. Optional and applied to two-component
  light/heavy hydrocarbon blends. Density increases correspondingly (the mass is conserved).
* **Compatibility (Wiehe oil compatibility model; Wiehe & Kennedy 2000)**: S_BN,mix = Σ v_i S_BN,i. The blend
  is predicted compatible if S_BN,mix > max I_N over components containing asphaltenes; the margin is
  reported. The rule does not handle order-of-mixing effects, which must be managed operationally.

### 3.9 Specifications

For each limit, the verdict uses the expanded uncertainty U:

| Verdict | Condition |
|---|---|
| pass | value within limits and [value − U, value + U] also within limits |
| marginal | value within limits but the uncertainty band crosses a limit ("confirm by measurement") |
| fail | value outside a limit |
| unknown | no value, not blendable, or a range that straddles a limit |

The overall verdict is the worst row verdict, in the order fail > unknown > marginal > pass. Built-in
specification sets are **illustrative subsets** and must be checked against the current edition of each standard.

### 3.10 Optimisation

Decision variables a_i ≥ 0 are amounts on the problem basis. For an increasing index I on basis b,

  I⁻¹(Σ f_i^b I(x_i)) ≤ L  ⇔  Σ a_i c_i (I(x_i) − I(L)) ≤ 0

where c_i converts one unit of amount on the problem basis into basis b (for example ρ_i for volume → mass).
The constraint is therefore **exactly linear** for every index rule, and for API (via SG) and AKI (when RON
and MON are volume-linear). The LP (HiGHS via SciPy) minimises cost subject to availability, total amount and
spec constraints. If it is infeasible, an elastic LP returns the smallest relaxation of each constraint that
would make it feasible. Non-linear specs (interaction models, distillation points, cetane index) are
verified afterwards with the full engine and reported.

---

## 4. Distillation

### 4.1 Curves

Curves are stored as (percent, T) on a volume or mass basis with a test method, pressure and quality.
Validation checks range, duplicates and monotonicity. Non-monotone data can be reconciled by isotonic
regression (pool-adjacent-violators), and the adjusted points are reported. Interpolation uses **PCHIP**
(monotone, no overshoot). Extrapolation uses the **Riazi (1989) distribution model**
(T − T₀)/T₀ = [(A/B) ln(1/(1 − x))]^(1/B), fitted to the data (1-D search on T₀, inner linear least squares),
and every extrapolated point is flagged.

### 4.2 Conversions

| Conversion | Method | Notes |
|---|---|---|
| D86 ↔ TBP | Daubert (1994), API TDB 3A1.1: TBP₅₀ = 0.8718 D86₅₀^1.0258 (°F); ΔTBP = A ΔD86^B per interval | default; exact inverse |
| D86 ↔ TBP | Riazi-Daubert (1986): TBP = a D86^b (K) at 0-95 % | alternative; exact inverse |
| D1160 → AET | Maxwell-Bonnell (1957), ASTM D1160 annex form; Kw = 12, no K correction | flagged |
| D1160 (AET) → TBP | taken as equivalent | flagged; the API TDB correction is on the roadmap |
| D2887 / D7169 → TBP | taken as approximately equivalent (mass basis) | flagged |

Converted curves are labelled correlated or estimated. The spread between the two D86↔TBP methods (about 5 K
in the validation case) indicates the method uncertainty.

### 4.3 Curve blending

Curves are converted to TBP on a common basis and blended by inverting the cumulative distributions:
the blend's percent distilled at temperature T is P_blend(T) = Σ f_i P_i(T), evaluated on a temperature grid
and inverted monotonically. The result is converted back to D86 if requested (within D86 applicability).

### 4.4 Characterisation (pseudo-components)

A TBP curve is cut into slices of about 5 K (cut points are always slice boundaries). For each slice:
Tb = T at mid-percent; SG from an assay density curve, or from the **constant Watson-K assumption**
SG_k = Tb_k^(1/3)/Kw with Kw solved in closed form so that the slices reproduce the whole-material SG exactly
(volume basis: Kw = Σ v_k Tb_k^(1/3)/SG); MW by Riazi-Daubert (1987); Tc and Pc by Kesler-Lee (1976);
ω by Kesler-Lee (the heavy-fraction branch requires Kw); other properties from property distribution curves at
the slice mid-percent. Warnings are issued for light ends and residues (constant Kw is approximate there),
for extrapolated MW (Tb outside 300-850 K) and for a large extrapolated share.

### 4.5 Cuts

A cut is the set of slices between its cut temperatures (TBP/AET). Cut properties come from **blending the
slices with the same engine used for any blend**, so, for example, cut viscosity uses Refutas and cut sulfur is
mass-weighted. Correlated extras (all labelled): MeABP, Watson K, refractive index (Riazi-Daubert, 70-300 g/mol),
HHV (Cragoe), flash point (Riazi, from D86 T10, kerosene and heavier), cetane index (D4737, diesel range),
pseudo-critical constants, and viscosity (Abbott 1971, **only** when no viscosity data exist and only for
distillates with MeABP ≤ 538 °C and physically ordered results).
Yield uncertainty: u(Y) = √Σ(dX/dT · u_T)² at each cut point, with u_T depending on the curve quality
(3 K measured or reference, 5 K calculated, 6 K correlated, 15 K estimated or assumed). Separation is ideal (sharp); this is stated on
every cut analysis. Closure compares recombined distribution curves with whole-material data (for example
sulfur) and flags deviations.

---

## 5. Petroleum correlations

| Quantity | Method | Range / note |
|---|---|---|
| MW | Riazi-Daubert (1987); (1980) alternative | Tb 300-850 K |
| Tc, Pc | Kesler-Lee (1976) | |
| ω | Kesler-Lee (1976), light and heavy (Tbr ≥ 0.8, needs Kw) branches | |
| Refractive index | Riazi-Daubert (1980/87) | MW 70-300 |
| Flash point | Riazi (2005) API method from D86 T10 | |
| Cetane index | ASTM D4737 A; D976 as a check | diesel range only |
| HHV | Channiwala-Parikh (2002) from elemental analysis; Cragoe (1929) from SG | |
| LHV | LHV = HHV − 2.442 × 8.936 × H(wt%)/100 (water latent heat at 25 °C) | exact bookkeeping |
| Viscosity-temperature | ASTM D341 Walther | |
| Viscosity from Kw, API | Abbott, Kaufmann & Domash (1971) | distillates only (see §4.5) |
| Thermal expansion | ASTM D1250-80 / API MPMS 11.1 (1980 form): VCF = exp(−α₆₀ΔT(1 + 0.8α₆₀ΔT)) | engineering use; custody transfer needs a certified current implementation |

---

## 6. Thermodynamics

* **Component database** (55 species) built reproducibly from the `chemicals` library: critical constants,
  ω, Tb, ideal-gas ΔHf/ΔGf/S° (ATcT/JANAF-based), Poling ideal-gas Cp polynomials with validity ranges, DIPPR 105
  liquid densities, IEC/NFPA safety data (LFL/UFL, flash point, AIT), and standard-state overrides for
  elemental sulfur and carbon.
* **Cubic EOS**: PR (1976; PR78 κ for ω > 0.491) and SRK (1972); van der Waals one-fluid mixing with k_ij.
  Fugacity coefficients are analytical. Liquid densities from a cubic EOS are not used for reporting.
* **Flash**: Rachford-Rice solved with Brent's method inside the asymptote bracket (negative flash allowed);
  Michelsen (1982) tangent-plane stability test with vapour-like and liquid-like trial phases; successive
  substitution on K = φᴸ/φⱽ; bubble and dew points; phase labelling from stability and density.
* **Activity models**: NRTL and Wilson with user parameters; Gibbs-Duhem consistency verified numerically
  in tests; modified Raoult's law.

---

## 7. Reactions

* **Formulas**: element counts with parentheses, charges (`SO4^2-`, `Fe+3`), hydrates (`CuSO4·5H2O`, `*`),
  phase tags (`(g)`, `(l)`, `(s)`, `(aq)`) and decimal lumps (`C12.5H26`).
* **Balancing**: rational null-space of the element-charge matrix (exact `Fraction` arithmetic); unique
  solutions are scaled to smallest integers; non-unique or impossible balances are reported explicitly.
* **Thermochemistry**: ΔH°(T) = ΔH°₂₉₈ + ∫ΔCp dT; ΔS°(T) likewise; ln K = −ΔG°(T)/RT. Outside Cp validity,
  Cp is held constant and the result is flagged as extrapolated. Species without data make the thermochemistry
  `incomplete`; heats and duties are then not reported.
* **Reactors** (flows in kmol/h, duty in kW; every run reports element, charge, mass and, when data are
  complete, energy balances):
  * *Conversion*: specified conversion of a key species or extent; sequential or parallel.
  * *Equilibrium*: minimise G/RT = Σ ξ_j ΔG°_j(T)/RT + Σ_gas n_i ln(y_i P/P°) over the extents (ideal gas,
    pure condensed phases at unit activity; SLSQP), with an exact bracketed solution for a single reaction.
    K can be overridden.
  * *Kinetic*: isothermal PFR or batch; power-law rates with Arrhenius k = A exp(−Ea/RT), optionally
    reversible r = r_f(1 − Q/K); catalyst activity a(t) = exp(−k_d t) or 1/(1 + k_d t); LSODA integration.
* **Hydrotreater (lumped)**: S_p = S_f exp(−k/LHSV) (n = 1) or
  [S_f^(1−n) + (n−1)k/LHSV]^(1/(1−n)); k = a·k₀·exp(−Ea/RT)·(p_H2/p_ref)^m; first-order HDN. H2 consumption
  from stoichiometric ratios (defaults 2 mol H2/mol S and 3 mol H2/mol N, user-adjustable, plus optional olefin and
  aromatic saturation). Liquid product = feed + H2 consumed − H2S − NH3 (no cracking assumed). All kinetic
  constants are user inputs, to be fitted to pilot or plant data.

---

## 8. Refinery balances

* **Closure**: total in = feeds + utilities in; total out = products + fuel + flare + measured losses + utilities out
  + inventory change; unaccounted = in − out; per-node and per-element balances (element flow = mass flow ×
  composition) with streams lacking data listed.
* **Reconciliation**: min Σ((x_j − m_j)/σ_j)² subject to A x = 0. Unmeasured flows are eliminated by the
  projection of Crowe, Garcia Campos & Hrymak (1983): Q A_u = 0, B = Q A_x,
  x̂ = m − Σ Bᵀ(BΣBᵀ)⁺ B m. Unmeasured flows are then estimated where observable.
* **Gross errors**: global test γ = rᵀ(BΣBᵀ)⁺r ~ χ²(rank B); measurement test on normalised adjustments with a
  Bonferroni-corrected critical value. The test calibration (false-alarm rate, power) is verified by simulation
  in the validation report.
* Default meter uncertainty, when none is given, is 1 % of flow (1σ). This is a stated assumption.

---

## 9. References

* API Technical Data Book - Petroleum Refining (Daubert & Danner, eds.), procedures 3A1.1, 2B2.1 and related.
* API MPMS Ch. 11.1 (ASTM D1250) and Ch. 12.3 (volumetric shrinkage).
* ASTM D86, D341, D976, D1160, D2887, D2892, D4737, D5236, D7169; ASTM D7152 (viscosity blending practice).
* Abbott, M.M., Kaufmann, T.G., Domash, L. (1971) Can. J. Chem. Eng. 49, 379.
* Channiwala, S.A., Parikh, P.P. (2002) Fuel 81, 1051.
* Crowe, C.M., Garcia Campos, Y.A., Hrymak, A. (1983) AIChE J. 29, 881.
* Daubert, T.E. (1994) Hydrocarbon Processing 73(9), 75.
* Hu, J., Burns, A.M. (1970) cloud, pour and flash point blending indices (equations as given in Riazi 2005).
* JCGM 100:2008 (GUM) and JCGM 101:2008 (Monte Carlo supplement).
* Kesler, M.G., Lee, B.I. (1976) Hydrocarbon Processing 55(3), 153.
* Maxwell, J.B., Bonnell, L.S. (1957) Ind. Eng. Chem. 49, 1187.
* Michelsen, M.L. (1982) Fluid Phase Equilibria 9, 1.
* Peng, D.Y., Robinson, D.B. (1976) Ind. Eng. Chem. Fundam. 15, 59; Soave, G. (1972) Chem. Eng. Sci. 27, 1197.
* Poling, B.E., Prausnitz, J.M., O'Connell, J.P. (2001) The Properties of Gases and Liquids, 5th ed.
* Riazi, M.R. (2005) Characterization and Properties of Petroleum Fractions, ASTM MNL50.
* Riazi, M.R., Daubert, T.E. (1980) Hydrocarbon Processing 59(3), 115; (1986) and (1987) as given in Riazi (2005).
* Wiehe, I.A., Kennedy, R.J. (2000) Energy & Fuels 14, 56.
* Chase, M.W. (1998) NIST-JANAF Thermochemical Tables, 4th ed.; Wagman et al. (1982) NBS tables.

Bibliographic details for journal articles are given as commonly cited; verify page numbers before formal
citation.
