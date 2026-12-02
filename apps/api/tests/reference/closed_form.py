"""Every closed-form reference case: the M2 cases (``derivations``), the M3 component and
fluid cases (``derivations_pumps``, ``derivations_valves``, ``derivations_branches``,
``derivations_fluids``), the M4 status-logic cases from the differential test
(``derivations_status``), the flow-controlled pump cases of CLAUDE.md D11
(``derivations_pump_control``), the assigned-flow node cases (``derivations_assigned_flow``,
TSD §4.8), the round-off floor of the energy stop test (``derivations_round_off``,
METHOD_VERSION 1.2.0), the equipment cases (``derivations_equipment``, proposal
equipment-pressure-drop.md §7.1), the orifice-plate cases (``derivations_orifice``, proposal
orifice-plate.md §7.1), the pressure relief valve cases (``derivations_relief``, proposal
pressure-relief-valve.md §7.1), the finite edge of a boundary's head
(``derivations_boundary_heads``, proposal open-defects-2.md §3 A2a) and an element beyond a dead
Crane tee leg that its own rule opens (``derivations_dead_tee_leg``, loose ends C item I, CLAUDE.md
D9). Each entry is a function named like its case file."""

from collections.abc import Callable

from tests.reference import (
    derivations,
    derivations_assigned_flow,
    derivations_boundary_heads,
    derivations_branches,
    derivations_dead_tee_leg,
    derivations_equipment,
    derivations_fluids,
    derivations_orifice,
    derivations_pump_control,
    derivations_pumps,
    derivations_relief,
    derivations_round_off,
    derivations_status,
    derivations_valves,
)
from tests.reference.case_format import ReferenceCase
from tests.reference.line import cite_line_fittings

CLOSED_FORM_CASES: tuple[Callable[[], ReferenceCase], ...] = derivations.CLOSED_FORM_CASES + tuple(
    cite_line_fittings(derive)
    for derive in (
        derivations_pumps.CASES
        + derivations_valves.CASES
        + derivations_branches.CASES
        + derivations_fluids.CASES
        + derivations_status.CASES
        + derivations_pump_control.CASES
        + derivations_assigned_flow.CASES
        + derivations_round_off.CASES
        + derivations_equipment.CASES
        + derivations_orifice.CASES
        + derivations_relief.CASES
        + derivations_boundary_heads.CASES
        + derivations_dead_tee_leg.CASES
    )
)
"""The M3 generators are wrapped so that their sources cite the line fittings they use."""
