# 09 - Assumptions and limitations

This list is deliberately explicit. Most items are also reported at run time: as assumptions on the result that
depends on them, or as info/warning issues. An item that is not reported at run time is marked *(documentation
only)*.

## 1. Data

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| D1 | **All shipped sample materials, recipes and the sample refinery are illustrative** (quality `assumed`, source "Illustrative sample data - NOT measured"). | They demonstrate workflows only and are not validation evidence. | Replace them with measured data before any engineering use. The dashboard shows a banner. |
| D2 | Values without a stated uncertainty contribute zero to propagated uncertainty. | The reported uncertainty is a lower bound. | Flagged (`lower_bound`, shown as `≥ U`); enter lab reproducibility (for example from the ASTM precision statement). |
| D3 | Method uncertainties for blending rules are engineering-judgement defaults where the literature gives none. | Uncertainty bands are indicative. | Labelled in each result's uncertainty basis; calibrate against site blend history (roadmap). |
| D4 | Built-in specification sets are **illustrative subsets** of EN 590, EN 228, Jet A-1 (ASTM D1655 / DEF STAN 91-091) and ISO 8217 RMG 380, and may not reflect the current editions. | They are not suitable for product release. | Verify each limit against the governing document, or define specs per request. |
| D5 | The component database is generated from the `chemicals` library (DIPPR-, ATcT- and IEC-derived values). | Accuracy is that of the source data. | Benchmarked against CoolProp and NBS in the validation report. |
| D7 | **Catalog templates** ("Kerosene (generic)", "VGO (generic)", ...) hold *typical* values of a product type within a stated typical range (quality `estimated`, confidence `low`, σ = range/4); MW, heating values and critical constants they do not state are estimated from those typical values. | They are orientation values, not data for a specific batch. | Labelled "generic template" in the UI; preflight reports "required properties are estimates only"; duplicate and replace with measured data. |
| D8 | Catalog pure-compound data come from the `chemicals`/`thermo` libraries (versions recorded per pack) using data tables only; temperature-dependent values only inside each method's validity range; predictive viscosity/surface-tension methods only for hydrocarbons. Values the libraries lack stay missing, and non-physical values are rejected at build time (for example the tabulated Tc of NaCl). | Some compounds have fewer properties than a commercial databank. | Missing values are shown as missing (never invented); enter or estimate them. |
| D9 | Composition-defined mixtures (LPG, fuel gases, ...) are computed with the blend engine assuming ideal mixing of the stated composition; the compositions of the built-in mixtures are illustrative. | Non-ideal effects (volume shrinkage, VLE) are not included. | Define site compositions; measure density/vapour pressure for custody transfer. |
| D10 | Estimated properties (`estimate`) use published correlations for petroleum fractions (Riazi-Daubert, Kesler-Lee, Cragoe, ASTM D4737, Abbott). | Outside their fitting range (non-hydrocarbons, residues) they can be poor. | Each estimate carries its method, inputs, reference and uncertainty; estimators refuse inputs out of range where the method defines one. |
| D6 | Whole-material properties are not distributed to cuts unless a property distribution curve is supplied. | Cut sulfur, metals and similar are unavailable without assay curves. | Provide property curves (see `examples/crude_assay.json`). The engine never invents a distribution. |

## 2. Blending

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| B1 | Volumetric mixing is ideal unless shrinkage is enabled; shrinkage (API MPMS 12.3) covers light hydrocarbon + crude pairs only. | Density and volume errors for light/heavy blends. | Enable shrinkage for two-component crude/NGL blends; measure otherwise. |
| B2 | Octane and cetane numbers blend linearly by volume unless interaction coefficients are supplied. | Errors of several octane numbers are possible (octane blends non-linearly). | Results are labelled LOW confidence; supply Morris-type I_ij from 50/50 blends. |
| B3 | Index rules (Refutas, Chevron, Hu-Burns, Wickey-Chittenden, RVP^1.25) are empirical. | Typical errors are a few percent (viscosity), 2-5 K (flash, pour, cloud) and about 1 kPa (RVP). | Measured overrides with deviation flags. |
| B4 | Missing component data give a range at the property's plausible bounds (missing share ≤ 50 %). | The range is wide and the value unknown. | The missing components are named; measure them. |
| B5 | Safety-critical properties without a mixing rule (autoignition, fire point, oxidation stability, water separation, ...) are not blended. | No value is reported. | Measure. The engine returns `not_blendable` with guidance. |
| B6 | Flash-point blending (index methods) can be non-conservative for blends containing very volatile components. | Real flash points may be lower. | Confidence is capped; a `marginal` verdict means "measure"; always measure for safety classification. |
| B7 | Compatibility uses the Wiehe model with user-supplied S_BN and I_N. | Order-of-mixing effects and asphaltene kinetics are not modelled. | Operational procedures; measure on the blend. |
| B8 | Temperature conversion of viscosity (ASTM D341) needs two measurements per component. | A component with one viscosity point cannot be moved to another temperature. | Flagged; supply two points. |
| B10 | Each property states the phases its blending rule applies to (any, same phase, condensed, liquid, gas). Blends outside that scope (for example viscosity or flash point of a gas + liquid mix) report the property as *not applicable*; vol% recipes that combine gases with liquids/solids are rejected (`BLEND.PHASE_BASIS`). | Fewer properties are reported for mixed-phase blends. | By design; use mass/mole bases and a flash calculation for phase behaviour. |
| B9 | Blend distillation is computed in TBP space. D86 is withheld above TBP95 = 420 °C and its end points are bounded by the component end points. | D86-derived properties are unavailable for crude and residue. | Use TBP/SimDist; this is by design. |

## 3. Distillation and characterisation

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| C1 | D86↔TBP conversions (Daubert 1994, Riazi-Daubert 1986) carry about 5-15 K method uncertainty, and more near the end points. | Cut-point placement uncertainty. | Use measured TBP (D2892/D5236); compare the two methods. |
| C2 | D1160 AET uses Maxwell-Bonnell with Kw = 12 and no Watson K correction; D1160 (AET) is taken as TBP without the API TDB low-end correction. | Errors of a few kelvin, larger below 50 % distilled. | Flagged; the correction is on the roadmap. |
| C3 | SimDist (D2887/D7169) is taken as an approximate mass-basis TBP. | Biased for aromatic-rich samples. | Flagged. |
| C4 | Extrapolated tails use the Riazi distribution model. | Residue end points (e.g. "FBP" of 1200 °C) are model artefacts. | Flagged per point; shown dashed; open-ended cuts are labelled "550+ °C". |
| C5 | Constant Watson K is used when no density distribution curve is given. | Slice SG is approximate for light ends and residue. | Supply an SG curve (assay); warnings are issued. |
| C6 | Cuts are ideal sharp separations. | Real columns have overlapping tails (for example 10-30 K ASTM gaps/overlaps). | Stated on every cut analysis; a tail model is on the roadmap. |
| C8 | ASTM D5177 curves are treated as equivalent to D5236 (vacuum pot-still) and converted as such, with a warning. | The small differences between the two procedures are ignored. | Flagged on the curve; use D5236 or TBP data where available. |
| C9 | Pseudo-components are ideal sharp cuts with properties correlated from the assay (MeABP, SG, Riazi-Daubert MW, Kesler-Lee Tc/Pc/ω). | Their accuracy is that of the assay and correlations. | Labelled `correlated` with the method; parent material recorded. |
| C7 | Riazi-Daubert MW is extrapolated outside Tb 300-850 K; the Abbott viscosity estimate is withheld for residues (MeABP > 538 °C). | Light-end and residue pseudo-properties are uncertain. | Flagged; measure residue properties. |

## 4. Thermodynamics

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| T1 | Cubic EOS (PR, SRK) without volume translation. | Liquid densities are 5-15 % off (not reported from the EOS); PR dense-gas Z is 2-3 % low. | DIPPR densities are used for liquids; see the validation report. |
| T2 | Polar and associating systems (water, amines, glycols, alcohols) are poorly represented. | Psat errors of about 5-10 % for water; wrong LLE. | CPA/SAFT and UNIFAC are on the roadmap; use NRTL/Wilson with fitted parameters for liquids. |
| T3 | Two-phase VLE only. | No LLE or VLLE (water + hydrocarbon). | Three-phase flash is on the roadmap. |
| T4 | k_ij = 0 unless supplied. | Errors for asymmetric mixtures (H2, CO2, H2S with hydrocarbons). | Supply k_ij from the literature. |
| T5 | Ideal-gas Cp polynomials are held constant outside their validity range. | Extrapolated enthalpies. | Flagged. |

## 5. Reactions

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| R1 | The equilibrium reactor assumes an ideal gas with pure condensed phases at unit activity. | Non-ideal and high-pressure effects are ignored. | K can be overridden; a fugacity-based equilibrium is on the roadmap. |
| R2 | Kinetic reactors are isothermal with power-law rates; kinetic constants are user inputs. | No energy balance on the reactor profile. | Fit constants to pilot or plant data; an adiabatic PFR is on the roadmap. |
| R3 | The hydrotreater is a lumped model with no cracking, stoichiometric H2 ratios as stated assumptions, and user k₀/Ea. | Indicative only for another catalyst or feed. | Calibrate to unit data. |
| R4 | Thermochemistry is incomplete for species not in the database (for example DBT lumps). | Duties are not reported. | Reported as `incomplete`; add species data. |

## 6. Refinery balances

| # | Assumption / limitation | Consequence | Mitigation |
|---|---|---|---|
| F1 | Steady state except stated tank inventory changes. | Transient hold-up is attributed to losses. | Enter inventory changes. |
| F2 | Measurement errors are independent, normal and unbiased; the default σ is 1 % of flow. | Reconciliation weights and test calibration depend on σ. | Enter meter uncertainties; the calibration is checked by simulation. |
| F3 | Reconciliation is on total mass flows only (linear); element balances are checked but not reconciled. | Composition data are not adjusted. | Bilinear component reconciliation is on the roadmap. |

## 7. Software and operations

| # | Limitation |
|---|---|
| S1 | Single-tenant; no authentication or authorisation. `X-APB-User` is self-declared. Do not expose on untrusted networks. |
| S2 | SQLite by default; concurrent multi-user write loads need PostgreSQL (supported through `APB_DATABASE_URL`). |
| S3 | PDF export is print-to-PDF from the browser. |
| S4 | The UI string catalogue is English only (the i18n structure is ready). |
| S5 | Volume correction uses the 1980 form of API MPMS 11.1 for engineering referencing; custody transfer requires a certified implementation of the current standard. |
| S6 | The original requirements list ASTM D5177 among the distillation methods. As far as we know, D5177 is not a distillation standard, so vacuum potstill distillation is handled as **ASTM D5236**. Please confirm the intended method *(documentation only)*. |

## 8. Recommended acceptance before operational use

1. Load a representative set of **measured** components and at least 20 historical blends with measured
   properties; compare predictions (the history re-run and export make this easy) and fit interaction
   coefficients for octane, cetane and pour/cloud where needed.
2. Validate cut yields and properties against the site's assay provider for two or three crudes.
3. Replace the illustrative specs with the governing documents and review each limit.
4. Run the validation report (`python backend/scripts/validation_report.py --with-tests`) in the target
   environment and archive it with the release.
