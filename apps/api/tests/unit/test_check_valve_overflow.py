"""An active check valve whose cracking head overflows (proposals/solver-limits.md §5 SB-3).

An active check valve opens once the head across it exceeds its cracking head h_c = Δp_c/(ρ g)
(CLAUDE.md D9: EPANET 2.2 cvstatus with the cracking head). The schema accepts a cracking
pressure up to 1e7 Pa and any density above 0, so h_c overflows: at 1e6 Pa below a density of
about 5.67e-304 kg/m³. Through 1.6.6 such a valve started open, its law h_c + c Q|Q| was not a
finite number at the first iterate and every solve stopped as diverged, naming the valve's law.
No head can exceed an infinite cracking head, so the valve starts closed and stays closed: the
true steady state, the one its rule gives on the finite side of the edge (h_c = 1.79769e+308 m,
closed by its rule). Its words say why, with no 'inf' in any text: the cracking head at that
pressure and density is above the largest floating-point number (1.79769e+308 m), and the flag
leaves ``crackingHead`` out of its details (JSON has no inf).

The edges are found by bisection over doubles with fluids' g (``test_boundary_head.edge``),
never from solver code. Expected heads are closed forms: with no flow every pipe loses nothing
and each side's EGL is its reservoir's level (CLAUDE.md D4, D7: p/(ρ g) = 0 at 0 Pa(g)).
"""

import json
import math
import re
import sys
from typing import Any

import pytest
from fluids.constants import g

from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.solver import solve_project

from .helpers import assigned_flow, custom_fluid, plug, reservoir
from .test_boundary_head import edge, line

MAX = sys.float_info.max
RHO = 5.0e-305
"""kg/m³: Δp_c/(ρ g) at 1e6 Pa overflows (asserted where used)."""
CRACKING = 1.0e6
ENERGY_TOL = 1.0e-7
"""m: the solver's energy stop test (CLAUDE.md D7, gga.ENERGY_TOL), restated."""
NOT_FINITE_TEXT = re.compile(r"\binf\b|\bnan\b|\binfinity\b", re.IGNORECASE)
OVERFLOW = (
    "its cracking head Δp_c/(ρ g), at a cracking pressure of 1e+06 Pa and the fluid's density "
    f"of 5e-305 kg/m³, is above the largest floating-point number ({MAX:.6g} m)"
)
"""The words that say why such a valve is closed (h_c not a finite number)."""


def valve(
    cid: str = "V1", valve_type: str = "check", status: str = "active", **kw: Any
) -> dict[str, Any]:
    return {
        "type": "valve",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "valveType": valve_type,
        "status": status,
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
        **kw,
    }


def check(cid: str = "V1", valve_type: str = "check", status: str = "active") -> dict[str, Any]:
    return valve(cid, valve_type, status, crackingPressure=CRACKING)


def gate(cid: str) -> dict[str, Any]:
    return valve(cid, "gate", "isolated")


def solve(*comps: dict[str, Any], rho: float = RHO) -> SolvedState:
    return solve_project(Project.model_validate(line(*comps, fluid=custom_fluid(rho))))


def texts(state: SolvedState) -> str:
    """Every text and value of the response (JSON), where 'inf' or 'nan' must never appear."""
    return json.dumps(state.model_dump(mode="json", by_alias=True), ensure_ascii=False)


def flags_of(state: SolvedState, code: str) -> list[Any]:
    return [f for f in state.flags if f.code == code]


@pytest.mark.parametrize("levels", [(20.0, 1.0), (1.0, 20.0)])
@pytest.mark.parametrize("valve_type", ["check", "stop_check"])
def test_a_check_valve_whose_cracking_head_overflows_starts_and_stays_closed(
    levels: tuple[float, float], valve_type: str
) -> None:
    """Forward (20 m → 1 m) and reverse (1 m → 20 m), a check valve and a stop-check (one class,
    ``CheckValve``): converged, the valve closed with no flow, each side at its reservoir's
    level, and CHECK_VALVE_CLOSED with the head across it and the overflow's words. 1.6.6: not
    converged, 'not a finite number in the law of 'V1''."""
    assert math.isinf(CRACKING / (RHO * g))
    up, down = levels
    state = solve(
        reservoir("R1", level=up), check(valve_type=valve_type), reservoir("R2", level=down)
    )
    assert state.converged, state.convergence.message
    result = state.valve_results["V1"]
    assert (result.state, result.flow) == ("closed", 0.0)
    assert state.link_results["L1"].flow == state.link_results["L2"].flow == 0.0
    for key, level in (("R1:port_1", up), ("V1:inlet", up), ("V1:outlet", down)):
        assert state.node_results[key].egl == pytest.approx(level, abs=ENERGY_TOL)
    [flag] = flags_of(state, "CHECK_VALVE_CLOSED")
    dh = state.node_results["V1:inlet"].egl - state.node_results["V1:outlet"].egl
    assert flag.component_id == "V1"
    assert flag.details == {"headDifference": dh}
    assert flag.message == (
        f"check valve 'V1' is closed: {OVERFLOW}, so the head across it ({dh:.6g} m) cannot "
        "exceed it in the forward direction"
    )
    assert flags_of(state, "NOT_CONVERGED") == []


def test_the_finite_side_of_the_edge_gives_the_same_state() -> None:
    """Continuity at the edge: one double above the density where 1e7 Pa overflows, h_c is
    finite (at most the largest double) and the valve is closed by its rule, with the same flows
    and heads as one double below, where h_c is not finite and the valve starts closed. Only
    the words differ: the finite side quotes h_c. 1.6.6: the infinite side did not converge."""
    infinite, finite = edge(1.0e7)
    h_c = 1.0e7 / (finite * g)
    assert math.isinf(1.0e7 / (infinite * g))
    assert math.isfinite(h_c)
    states = []
    for rho in (infinite, finite):
        comps = [
            reservoir("R1", level=20.0),
            valve(crackingPressure=1.0e7),
            reservoir("R2", level=1.0),
        ]
        state = solve(*comps, rho=rho)
        assert state.converged, state.convergence.message
        states.append(state)
    below, above = states
    assert below.valve_results["V1"].state == above.valve_results["V1"].state == "closed"
    for key in ("R1:port_1", "V1:inlet", "V1:outlet", "R2:port_1"):
        assert below.node_results[key].egl == above.node_results[key].egl
    assert above.valve_results["V1"].flow == below.valve_results["V1"].flow == 0.0
    [quoted] = flags_of(above, "CHECK_VALVE_CLOSED")
    assert quoted.details["crackingHead"] == h_c
    [words] = flags_of(below, "CHECK_VALVE_CLOSED")
    assert "crackingHead" not in words.details


def test_no_text_prints_inf_and_the_trace_and_methods_say_why() -> None:
    """No 'inf' or 'nan' in any text or value of the response: the flags, the trace (its rows
    leave out the cracking head's, which is not a finite number), the methods summary and the
    convergence message. The trace's notes and the methods summary give the overflow's words;
    1.6.6 printed 'inf m' (and could not converge)."""
    state = solve(reservoir("R1", level=20.0), check(), reservoir("R2", level=1.0))
    assert state.converged, state.convergence.message
    assert NOT_FINITE_TEXT.search(texts(state)) is None
    trace = state.trace.elements["V1"]
    assert "Cracking head h_c" not in [v.name for v in trace.intermediates]
    assert (
        "The cracking head h_c = Δp_c/(ρ g), at a cracking pressure of 1e+06 Pa and the fluid's "
        f"density of 5e-305 kg/m³, is above the largest floating-point number ({MAX:.6g} m), "
        "so it has no value here: no head across the valve can exceed it, so the valve starts "
        "closed and stays closed (EPANET 2.2 cvstatus opens it only above h_c + Htol)."
    ) in trace.notes
    assert (
        "Closed: its cracking head is above the largest floating-point number, so the head "
        "across it, EGL_in − EGL_out = 19 m, cannot exceed h_c + Htol; it started closed and "
        "no head opens it (EPANET 2.2 cvstatus)."
    ) in trace.notes
    [valves] = [s for s in state.trace.methods.sections if s.title == "Valves"]
    assert any(
        "An active check valve whose cracking head Δp_c/(ρg) is above the largest "
        "floating-point number at the fluid's density starts closed and stays closed: no head "
        "across it can exceed it ('V1')." in item
        for item in valves.items
    )


def test_a_valve_closed_off_reads_as_a_locked_closed_one() -> None:
    """Closed off between two isolated gates (3e): converged, and its ISOLATED_SECTION flags
    split as for the same layout with the valve locked closed ('CV1, G1' and 'CV1, G2', a D13
    zero-flow label; 1.6.6: one flag 'CV1, G1, G2', the valve open). Before a plug, the
    closed-off flag gives the overflow's words, with no crackingHead (1.6.6: not converged)."""
    states = {}
    for status in ("active", "locked_closed"):
        comps = [
            reservoir("R1", level=20.0),
            gate("G1"),
            check("CV1", status=status),
            gate("G2"),
            reservoir("R2", level=1.0),
        ]
        states[status] = solve(*comps)
        assert states[status].converged, states[status].convergence.message

    def isolated(state: SolvedState) -> list[tuple[str, Any]]:
        return sorted((f.message, f.details) for f in flags_of(state, "ISOLATED_SECTION"))

    assert isolated(states["active"]) == isolated(states["locked_closed"])
    assert [d["componentIds"] for _, d in isolated(states["active"])] == ["CV1, G1", "CV1, G2"]
    assert flags_of(states["active"], "CHECK_VALVE_CLOSED") == []

    dead = solve(reservoir("R1", level=20.0), check("CV1"), plug("PL"))
    assert dead.converged, dead.convergence.message
    [flag] = flags_of(dead, "CHECK_VALVE_CLOSED")
    assert flag.details == {}
    assert flag.message == (
        f"check valve 'CV1' is closed: {OVERFLOW}, so no head across it can exceed it in the "
        "forward direction, and the section on its other side is closed off"
    )
    assert NOT_FINITE_TEXT.search(texts(dead)) is None


def test_a_demand_beyond_it_has_no_steady_state_and_no_inf_in_the_words() -> None:
    """R1 → the valve → an assigned flow of 0.01 m³/s: no head opens the valve, so no reservoir
    reaches the demand and the solve ends not converged with that reason (an assigned flow is
    no fixed head, CLAUDE.md D12), naming the valve, never its law (1.6.6: the law of 'V1')."""
    state = solve(reservoir("R1", level=20.0), check(), assigned_flow("AF1", 0.01))
    assert not state.converged
    message = state.convergence.message
    assert message.startswith("no reservoir or reference node reaches assigned-flow node 'AF1'")
    assert "'V1'" in message
    assert "not a finite number" not in message
    assert NOT_FINITE_TEXT.search(texts(state)) is None
