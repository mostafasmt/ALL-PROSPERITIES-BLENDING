"""Library of representative refinery and chemical reactions.

Model-compound reactions illustrate each process class; they are balanced
(verified by the test suite) and, where all species are in the component
database, carry full thermochemistry. Lumped refinery conversions (e.g. FCC or
hydrocracking of a whole gas oil) are handled with yield vectors / lumped
models, not with single model-compound equations.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LibraryReaction:
    id: str
    name: str
    category: str
    equation: str
    notes: str = ""


LIBRARY: list[LibraryReaction] = [
    LibraryReaction("hds_thiophene", "HDS of thiophene", "hydrotreating", "C4H4S + 4 H2 -> nC4H10 + H2S",
                    "Model compound for thiophenic sulfur in naphtha."),
    LibraryReaction("hds_dbt_dds", "HDS of dibenzothiophene (direct desulfurization)", "hydrotreating",
                    "DBT + 2 H2 -> C12H10 + H2S", "Biphenyl product; refractory sulfur model in diesel."),
    LibraryReaction("hds_mercaptan", "Mercaptan hydrogenolysis", "hydrotreating", "CH3SH + H2 -> CH4 + H2S"),
    LibraryReaction("hdn_pyridine", "HDN of pyridine", "hydrotreating", "C5H5N + 5 H2 -> nC5H12 + NH3"),
    LibraryReaction("olefin_sat", "Olefin saturation", "hydrotreating", "C3H6 + H2 -> C3H8"),
    LibraryReaction("benzene_sat", "Benzene saturation", "hydrotreating", "C6H6 + 3 H2 -> C6H12",
                    "C6H12 here is cyclohexane."),
    LibraryReaction("hydrocracking_c16", "Hydrocracking of n-hexadecane", "hydrocracking",
                    "nC16H34 + H2 -> 2 nC8H18"),
    LibraryReaction("fcc_decane", "Catalytic cracking of n-decane", "catalytic_cracking",
                    "nC10H22 -> nC7H16 + C3H6", "Beta-scission model: paraffin -> paraffin + olefin."),
    LibraryReaction("reforming_dehydrogenation", "Naphthene dehydrogenation", "reforming", "MCH <=> C7H8 + 3 H2",
                    "Methylcyclohexane to toluene; strongly endothermic, equilibrium limited."),
    LibraryReaction("reforming_dehydrocyclization", "Paraffin dehydrocyclization", "reforming",
                    "nC7H16 -> C7H8 + 4 H2"),
    LibraryReaction("isomerization_c4", "Butane isomerization", "isomerization", "nC4H10 <=> iC4H10"),
    LibraryReaction("alkylation_c4", "Isobutane/isobutylene alkylation", "alkylation", "iC4H10 + iC4H8 -> iC8H18"),
    LibraryReaction("polymerization_c3", "Propylene dimerization", "polymerization", "2 C3H6 -> C6H12",
                    "Hexene isomers; C6H12 formula is shared with cyclohexane (thermo not linked)."),
    LibraryReaction("claus_thermal", "Claus thermal stage", "sulfur_recovery", "H2S + 3/2 O2 -> SO2 + H2O"),
    LibraryReaction("claus_catalytic", "Claus catalytic stage", "sulfur_recovery", "2 H2S + SO2 <=> 3 S + 2 H2O",
                    "Product as rhombic sulfur (standard state); use S2/S8 for vapour sulfur."),
    LibraryReaction("claus_catalytic_s8", "Claus reaction to S8 vapour", "sulfur_recovery",
                    "16 H2S + 8 SO2 <=> 3 S8 + 16 H2O"),
    LibraryReaction("cos_hydrolysis", "COS hydrolysis", "sulfur_recovery", "COS + H2O -> CO2 + H2S"),
    LibraryReaction("scot_reduction", "SO2 reduction (tail-gas treating)", "reduction",
                    "SO2 + 3 H2 -> H2S + 2 H2O"),
    LibraryReaction("amine_h2s", "H2S absorption in MDEA", "amine_treating", "H2S + MDEA <=> C5H14NO2^+ + HS^-",
                    "Protonated MDEA; ionic species have no ideal-gas thermochemistry."),
    LibraryReaction("amine_co2", "CO2 absorption in MDEA (bicarbonate)", "amine_treating",
                    "CO2 + H2O + MDEA <=> C5H14NO2^+ + HCO3^-"),
    LibraryReaction("combustion_ch4", "Methane combustion", "combustion", "CH4 + 2 O2 -> CO2 + 2 H2O"),
    LibraryReaction("combustion_h2", "Hydrogen combustion", "combustion", "H2 + 1/2 O2 -> H2O"),
    LibraryReaction("combustion_h2s", "H2S combustion (flare)", "combustion", "2 H2S + 3 O2 -> 2 SO2 + 2 H2O"),
    LibraryReaction("smr", "Steam methane reforming", "hydrogen_production", "CH4 + H2O <=> CO + 3 H2"),
    LibraryReaction("wgs", "Water-gas shift", "hydrogen_production", "CO + H2O <=> CO2 + H2"),
    LibraryReaction("so2_oxidation", "SO2 oxidation", "oxidation", "2 SO2 + O2 <=> 2 SO3"),
    LibraryReaction("coke_burn", "Coke combustion (FCC regenerator)", "combustion", "C + O2 -> CO2"),
]


def get(reaction_id: str) -> LibraryReaction:
    for r in LIBRARY:
        if r.id == reaction_id:
            return r
    from apb.core.errors import NotFoundError
    raise NotFoundError(f"unknown library reaction '{reaction_id}'", code="REACTION.UNKNOWN")
