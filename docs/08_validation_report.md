# 08 - Validation report

_Generated 2026-09-29 23:20 UTC by `backend/scripts/validation_report.py` with engine 0.1.0, Python 3.11.15. Regenerate after any engine change; every number below is computed, none is typed in._

## Summary

* **40 checks, 40 passed, 0 failed.**
* External-reference checks (accuracy): 20; hand-calculation checks (implementation): 6; internal-consistency and statistical checks: 14.
* Acceptance limits are the expected accuracy of each method (published or measured here), not slack chosen to make a test pass. Where a method is known to be poor (cubic EOS for water, Abbott viscosity for residues) the report says so and the engine flags or withholds the result.
* The sample materials in the application are **illustrative** and are not used as validation evidence.

## 1. Accuracy against independent references

### Vapour pressure: Peng-Robinson and SRK vs CoolProp (Helmholtz reference EOS)

| Component | T [K] | CoolProp [kPa] | PR [kPa] | PR dev. | SRK [kPa] | SRK dev. |
|---|---:|---:|---:|---:|---:|---:|
| Methane | 150 | 1039.96 | 1047.06 | +0.68 % | 1051.14 | +1.07 % |
| Ethane | 250 | 1300.84 | 1304.04 | +0.25 % | 1316.49 | +1.20 % |
| Propane | 298.15 | 952.07 | 951.72 | -0.04 % | 962.19 | +1.06 % |
| n-Butane | 298.15 | 243.29 | 242.34 | -0.39 % | 243.13 | -0.07 % |
| Isobutane | 298.15 | 350.67 | 348.95 | -0.49 % | 351.33 | +0.19 % |
| n-Pentane | 320 | 144.37 | 143.90 | -0.33 % | 143.91 | -0.32 % |
| n-Hexane | 298.15 | 20.16 | 20.41 | +1.21 % | 19.81 | -1.75 % |
| n-Heptane | 350 | 51.37 | 51.51 | +0.26 % | 50.93 | -0.85 % |
| Benzene | 298.15 | 12.69 | 13.57 | +6.86 % | 12.87 | +1.36 % |
| Toluene | 350 | 34.82 | 34.98 | +0.45 % | 34.09 | -2.11 % |
| Hydrogen sulfide | 250 | 489.34 | 490.40 | +0.22 % | 487.75 | -0.33 % |
| Carbon dioxide | 250 | 1785.04 | 1770.93 | -0.79 % | 1793.80 | +0.49 % |
| Water | 373.15 | 101.42 | 96.36 | -4.99 % | 92.70 | -8.59 % |

Water (polar) is included to show the known limitation of a cubic EOS with the Soave alpha function; use a CPA/SAFT model (roadmap) for accurate water/amine/glycol systems.

### Gas compressibility factor Z vs CoolProp

| Gas | T [K] | p [MPa] | CoolProp Z | PR Z | PR dev. | SRK Z | SRK dev. |
|---|---:|---:|---:|---:|---:|---:|---:|
| Methane | 300 | 10 | 0.8556 | 0.8339 | -2.53 % | 0.8706 | +1.76 % |
| Nitrogen | 300 | 20 | 1.0568 | 1.0277 | -2.75 % | 1.0760 | +1.82 % |
| Carbon dioxide | 350 | 5 | 0.8437 | 0.8292 | -1.72 % | 0.8492 | +0.64 % |
| Hydrogen | 300 | 10 | 1.0598 | 1.0349 | -2.35 % | 1.0554 | -0.42 % |
| Ethane | 400 | 5 | 0.8516 | 0.8334 | -2.14 % | 0.8582 | +0.77 % |

Cubic EOS without volume translation: PR under-predicts dense-gas Z by 2-3 %; SRK is within about 2 %. Liquid densities from a cubic EOS are poor (5-15 %); the engine therefore uses DIPPR correlations for liquid density, not the EOS.

### Component database vs CoolProp

| Component | Tc DB [K] | Tc CoolProp | dev. | Pc DB [bar] | Pc CoolProp | dev. | ρL(15 °C) DB | CoolProp | dev. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Methane | 190.56 | 190.56 | -0.000 % | 45.99 | 45.99 | -0.00 % | — | — | — |
| Propane | 369.89 | 369.89 | -0.000 % | 42.51 | 42.51 | +0.00 % | 506.6 | 507.5 | -0.18 % |
| n-Butane | 425.12 | 425.13 | -0.000 % | 37.96 | 37.96 | -0.00 % | 585.0 | 584.3 | +0.12 % |
| Benzene | 562.02 | 562.02 | +0.000 % | 49.07 | 49.06 | +0.02 % | 882.9 | 884.1 | -0.13 % |
| Water | 647.10 | 647.10 | +0.000 % | 220.64 | 220.64 | +0.00 % | — | — | — |
| Carbon dioxide | 304.13 | 304.13 | -0.000 % | 73.77 | 73.77 | +0.00 % | — | — | — |
| Hydrogen sulfide | 373.10 | 373.10 | -0.000 % | 90.00 | 89.99 | +0.01 % | — | — | — |
| n-Heptane | 540.20 | 541.23 | -0.190 % | 27.36 | 27.74 | -1.37 % | — | — | — |
| n-Hexane | 507.82 | 507.82 | +0.000 % | 30.44 | 30.44 | -0.00 % | 664.9 | 663.8 | +0.17 % |

### Summary of external comparisons

| Case | Reference | Computed | Deviation | Acceptance | Result | Source (reference) |
|---|---:|---:|---:|---:|---|---|
| Psat AAD, 12 non-polar/weakly polar fluids (PR) | CoolProp | 1.00 % |  | ≤ 3 % | ✓ pass | CoolProp 6 (Helmholtz EOS) |
| Psat AAD, 12 non-polar/weakly polar fluids (SRK) | CoolProp | 0.90 % |  | ≤ 3 % | ✓ pass | CoolProp 6 (Helmholtz EOS) |
| Dense-gas Z, max abs. deviation (PR) | CoolProp | 2.75 % |  | ≤ 3 % | ✓ pass | CoolProp 6 |
| Dense-gas Z, max abs. deviation (SRK) | CoolProp | 1.82 % |  | ≤ 2.5 % | ✓ pass | CoolProp 6 |
| Critical temperatures, max abs. deviation | CoolProp | 0.190 % |  | ≤ 0.5 % | ✓ pass | CoolProp 6 |
| ΔH°r(298 K): Methane combustion, LHV basis | -802.3 kJ/mol | -802.6 kJ/mol | -0.28 kJ/mol | ± 1.5 kJ/mol | ✓ pass | NIST-JANAF / NIST WebBook |
| ΔH°r(298 K): Methane combustion, HHV basis | -890.3 kJ/mol | -890.6 kJ/mol | -0.30 kJ/mol | ± 1.5 kJ/mol | ✓ pass | NIST-JANAF / NIST WebBook |
| ΔH°r(298 K): Water-gas shift | -41.2 kJ/mol | -41.1 kJ/mol | +0.07 kJ/mol | ± 1.5 kJ/mol | ✓ pass | NIST-JANAF / NIST WebBook |
| ΔH°r(298 K): H2S oxidation (Claus thermal stage) | -518.0 kJ/mol | -518.0 kJ/mol | -0.02 kJ/mol | ± 1.5 kJ/mol | ✓ pass | NIST-JANAF / NIST WebBook |
| ΔH°r(298 K): Steam methane reforming | 206.1 kJ/mol | 205.8 kJ/mol | -0.27 kJ/mol | ± 1.5 kJ/mol | ✓ pass | NIST-JANAF / NIST WebBook |
| WGS log10 K at 1000 K | 0.156 (K = 1.43) | 0.153 (K = 1.42) | -0.003 | ± 0.03 | ✓ pass | JANAF log Kf: CO2 20.677, CO 10.459, H2O 10.062 |
| Methane H(1000 K) − H(298 K) | 38.18 kJ/mol | 38.47 kJ/mol | +0.76 % | ± 1.5 % | ✓ pass | NIST-JANAF (Chase 1998) |
| ΔfG°(298 K), 7 species, max abs. deviation | NBS tables | 0.42 kJ/mol |  | ≤ 0.6 kJ/mol | ✓ pass | Wagman et al. (1982) NBS tables |
| n-heptane MW, Riazi-Daubert (1987) | 100.20 | 100.19 | -0.01 % | ± 5 % | ✓ pass | Poling, Prausnitz & O'Connell (2001) |
| n-heptane Tc, Kesler-Lee | 540.2 K | 539.9 K | -0.05 % | ± 1 % | ✓ pass | Poling et al. (2001) |
| n-heptane Pc, Kesler-Lee | 27.40 bar | 26.56 bar | -3.07 % | ± 5 % | ✓ pass | Poling et al. (2001) |
| n-heptane ω, Kesler-Lee | 0.350 | 0.349 | -0.0008 | ± 0.01 | ✓ pass | Poling et al. (2001) |
| n-heptane nD20, Riazi-Daubert | 1.3876 | 1.3719 | -1.13 % | ± 1.5 % | ✓ pass | Poling et al. (2001) |
| Methane HHV, Channiwala-Parikh (C, H wt%) | 55.51 MJ/kg | 55.75 MJ/kg | +0.42 % | ± 1.5 % (published AAE 1.45 %) | ✓ pass | HHV from ATcT/JANAF ΔHf in component DB |
| Cetane index D4737-A vs D976 (typical diesel) | 53.2 (D976) | 53.5 (D4737) | +0.30 | ± 1.5 (methods agree) | ✓ pass | two independent ASTM correlations |

## 2. Implementation checks (published equation evaluated independently)

| Case | Reference | Computed | Deviation | Acceptance | Result | Source (equation) |
|---|---:|---:|---:|---:|---|---|
| API MPMS 12.3 shrinkage: 1000 bbl 86.5° API gasoline + 5000 bbl 30.7° API crude | 0.2910 % | 0.2910 % | +0.0e+00 | exact | ✓ pass | S = 4.86e-8 C (100−C)^0.819 G^2.28 |
| Maxwell-Bonnell AET: 200 °C at 10 mmHg (Kw = 12) | 348.82 °C | 348.82 °C | +0.0e+00 K | ± 0.01 K | ✓ pass | ASTM D1160 annex form of Maxwell & Bonnell (1957) |
| Maxwell-Bonnell identity at 760 mmHg | 600.00 K | 600.17 K | +0.174 K | ± 0.2 K | ✓ pass | definition |
| Refutas 50/50 mass: 1 cSt + 1000 cSt | 6.7017 cSt | 6.7017 cSt | +0.0e+00 % | exact | ✓ pass | VBN = 14.534 ln ln(ν+0.8) + 10.975 |
| Le Chatelier LFL, 50/50 methane (5.0) + propane (2.1) | 2.9577 vol% | 2.9577 vol% | 0 | exact | ✓ pass | Le Chatelier (1891) |
| Cragoe HHV at SG 0.876 | 45.169 MJ/kg | 45.169 MJ/kg | +0.0e+00 | ± 0.01 | ✓ pass | NBS Misc. Publ. 97 (1929) |

## 3. Conservation and internal consistency

| Case | Reference | Computed | Deviation | Acceptance | Result | Source (principle) |
|---|---:|---:|---:|---:|---|---|
| Reaction library (27 reactions): atoms & charge balanced | all balanced | all balanced | max mass residual 2.8e-14 g/mol | exact (rational arithmetic) | ✓ pass | stoichiometry |
| Conversion reactor (CH4 combustion, X = 0.9): element & mass closure | 0 | elements 0.0e+00 mol/h; mass 0.0e+00 kg/h |  | < 1e-9 | ✓ pass | conservation |
| Hydrotreater (lumped HDS/HDN): sulfur & total mass closure | 0 | S 0.0e+00; mass 0.0e+00 kg/h |  | < 1e-6 | ✓ pass | conservation |
| Constant-Kw characterisation reproduces whole-crude SG | 0.835000 | 0.835000 | +1.1e-13 % | < 1e-8 % | ✓ pass | closed-form closure |
| Cut yields sum (7-cut crude scheme) | 100 vol% / 100 wt% | 100.000000000 / 100.000000000 | +0.0e+00 | < 1e-6 | ✓ pass | conservation |
| D86 → TBP → D86 round trip (daubert_1994) | identity | max 0.000 K |  | < 0.5 K | ✓ pass | inverse consistency |
| D86 → TBP → D86 round trip (riazi_daubert_1986) | identity | max 0.000 K |  | < 0.5 K | ✓ pass | inverse consistency |
| D86 → TBP: Daubert 1994 vs Riazi-Daubert 1986 (kerosene) | — | max spread 4.7 K |  | ≤ 15 K (method uncertainty) | ✓ pass | two published methods |
| Density blend uncertainty: Monte Carlo vs linear GUM | 0.9250 kg/m³ (GUM) | 0.9248 kg/m³ (MC) | -0.02 % | ± 5 % (near-linear rule) | ✓ pass | JCGM 100 vs JCGM 101 |

## 4. Statistical calibration of data reconciliation

The sample network has 19 streams and 7 degrees of redundancy. Reconciled values were taken as the true state; Gaussian noise with each meter's σ was added and the data reconciled 1000 times without and 1000 times with a +6σ bias on the crude receipt meter.

| Case | Reference | Computed | Deviation | Acceptance | Result | Source (principle) |
|---|---:|---:|---:|---:|---|---|
| Reconciled flows satisfy all balances (sample network) | 0 | max node imbalance 2.2e-11 kg/h |  | < 1e-6 kg/h | ✓ pass | constraints |
| Mean of γ under H0 (1000 simulated data sets) | 7 (= dof) | 6.80 | -0.20 | ± 0.35 (3 s.e.) | ✓ pass | χ² distribution |
| Global-test false-alarm rate at α = 0.05 | 5.0 % | 3.7 % | -1.3 pp | ± 2.1 pp (3 s.e.) | ✓ pass | test calibration |
| Detection of a 6σ bias on crude receipt | high power | 96.7 % |  | ≥ 80 % | ✓ pass | test power |
| ... and the biased meter flagged as suspect | — | 96.7 % |  | ≥ 60 % | ✓ pass | measurement test (Bonferroni) |

## 5. Automated test suites

| Suite | Result |
|---|---|
| Backend (pytest: unit, property-based, golden, benchmark, integration, API) | 439 passed, 0 failed |
| Backend branch coverage (engine + server) | 94 % |
| Safety / input validation module (`apb.core.validation`) | 100 % |
| Frontend (vitest) | 70 passed |

<details><summary>Engine coverage by module</summary>

```
src/apb/__init__.py                              2      0      0      0   100%
src/apb/blending/__init__.py                     0      0      0      0   100%
src/apb/blending/basis.py                      184      6     76      3    97%   106-113, 177, 257->272
src/apb/blending/engine.py                     675     28    270     15    95%   235-236, 331->335, 404->409, 471-472, 487-488, 531->529, 566-567, 595->597, 652-658, 720-721, 728, 750, 759, 769-773, 813, 823-824, 896->893, 928->933, 930
src/apb/blending/optimizer.py                  191      3     60      3    98%   103, 245, 256
src/apb/blending/rules.py                      114      0     28      0   100%
src/apb/blending/specs.py                      116      0     34      0   100%
src/apb/catalog/__init__.py                      4      0      0      0   100%
src/apb/catalog/completeness.py                 98      6     42      7    91%   129, 142, 146, 148, 150, 167, 195->194
src/apb/catalog/compounds.py                   392     66    154     40    77%   169, 190-192, 218, 221, 225, 229-235, 243-244, 249-250, 251->245, 260-261, 268-269, 270->265, 272, 294-298, 299->301, 306, 315, 377-380, 385, 387, 393, 396, 419->422, 422->425, 425->428, 429->432, 433->436, 441->444, 454->459, 467->471, 473-474, 477, 482, 488, 497-498, 502-503, 513, 520-523, 529, 532-533, 535, 564-575, 582->578, 591, 593->596, 603-606, 608->exit, 637
src/apb/catalog/entry.py                        76      4     22      4    92%   34, 81-82, 96->95, 100->99, 105
src/apb/catalog/pseudo.py                       53      2     16      3    93%   43, 55, 78->85
src/apb/catalog/registry.py                    204     16     68     11    90%   63, 76-77, 97, 120, 129-130, 140, 142->exit, 153, 171->159, 180->193, 217-220, 227, 235, 277
src/apb/catalog/taxonomy.py                     41      5      6      1    83%   31, 39-42
src/apb/core/__init__.py                         0      0      0      0   100%
src/apb/core/errors.py                          52      0      4      0   100%
src/apb/core/numerics.py                        42      0     14      0   100%
src/apb/core/provenance.py                     143      3     30      4    96%   63, 120->122, 209, 211
src/apb/core/units.py                          359     15     80      8    95%   87, 91, 111, 113, 116, 335-337, 362, 412, 424, 487-488, 568, 572
src/apb/core/validation.py                     155      0     90      0   100%
src/apb/correlations/__init__.py                 0      0      0      0   100%
src/apb/correlations/petroleum.py              190      1     46      2    99%   183, 377->383
src/apb/correlations/registry.py               292     44    114     20    82%   85, 91-95, 102, 109-110, 138, 142, 148, 167, 188-201, 219-220, 227->231, 231->235, 240-241, 255-263, 272-274, 284-288, 298->302, 304->308, 331->340, 353-354, 403->420, 408-409, 413, 438, 440
src/apb/data/__init__.py                         0      0      0      0   100%
src/apb/distillation/__init__.py                 0      0      0      0   100%
src/apb/distillation/blending.py                69      1     28      1    98%   64
src/apb/distillation/characterization.py       130      5     34      5    94%   51, 72, 104->103, 129, 142, 147, 150->161
src/apb/distillation/conversions.py            122      2     64      1    98%   193-197
src/apb/distillation/curves.py                 198      1     58      1    99%   278
src/apb/distillation/cuts.py                   223      3     66     10    96%   97, 153, 249->254, 254->302, 261->268, 268->272, 289->302, 294->298, 304->303, 363
src/apb/io/__init__.py                           0      0      0      0   100%
src/apb/io/serialization.py                     96      6     34      3    93%   81, 118, 121-122, 124, 171
src/apb/io/tables.py                           175     11     78      7    93%   45, 53, 60, 69-70, 74, 76, 146-147, 158-159
src/apb/models/__init__.py                       2      0      0      0   100%
src/apb/models/material.py                     203     10     56      5    93%   174, 179, 181, 189, 236, 244, 303-307
src/apb/plugins.py                             113     13     18      2    82%   66-69, 89, 101-103, 110, 114-116, 141
src/apb/properties/__init__.py                   3      0      0      0   100%
src/apb/properties/catalog.py                   54      0      0      0   100%
src/apb/properties/registry.py                 135      1     24      1    99%   195
src/apb/reactions/__init__.py                    0      0      0      0   100%
src/apb/reactions/formula.py                   107      3     52      3    96%   62, 137, 149
src/apb/reactions/hds.py                       122      0     28      0   100%
src/apb/reactions/library.py                    16      0      4      0   100%
src/apb/reactions/reactors.py                  315     12    142     13    94%   36, 96, 107->103, 215, 223, 252->254, 266, 286-288, 293, 332, 405->404, 419, 433
src/apb/reactions/stoichiometry.py             279      4     88      3    98%   255, 297-300, 357
src/apb/refinery/__init__.py                     0      0      0      0   100%
src/apb/refinery/balance.py                    246      0     90      2    99%   156->158, 243->234
src/apb/refinery/network.py                     95      1     38      0    99%   62
src/apb/samples.py                              36      0      4      0   100%
src/apb/thermo/__init__.py                       0      0      0      0   100%
src/apb/thermo/activity.py                      41      0     10      0   100%
src/apb/thermo/components.py                   120      0     14      0   100%
src/apb/thermo/eos.py                          135      5     32      3    95%   51, 168-170, 179
src/apb/thermo/flash.py                        148      8     40      6    93%   73->80, 97, 143-145, 151, 171, 190, 194
src/apb/uncertainty/__init__.py                  0      0      0      0   100%
src/apb/uncertainty/propagation.py              49      0      6      0   100%
```

</details>

## Known limitations shown by this validation

* Cubic EOS: water/polar systems (Psat error ~5-10 %) and liquid densities; use CPA/SAFT (roadmap).
* Blending of octane/cetane is linear by default and labelled LOW confidence; accuracy requires interaction coefficients fitted to the refinery's own blend data.
* Distillation conversions carry ~5-15 K method uncertainty (spread between published methods above).
* Viscosity estimated from Kw/API (Abbott) is withheld for residues (MeABP > 538 °C); measure instead.
* No blend-property prediction here has been validated against a proprietary refinery data set; that is the recommended acceptance step before operational use (see 09_assumptions_limitations.md).
