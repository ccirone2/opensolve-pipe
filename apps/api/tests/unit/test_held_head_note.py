"""An active PRV or PSV whose held head overflows, or whose balance at it does, where the steady
state needs it active: the message names it (proposal solver-limits.md §5 SB-4; method 1.6.7).

The active state's inner solve diverges at its first iterate: its held head z + p/(ρ g) is not a
finite number (4a, 4b), or it is (−1.79769e308 m at the finite side of the edge, 4e) and the
energy balance at it is not. The status rules then leave the active state, and the solve ends with
the closed state's message, "no reservoir … reaches …", which named no overflow (1.6.6). Where the
loop ends not converged, the message now names each active PRV or PSV whose active inner solve
diverged so and which the loop left out of that state, with that solve's message and the pressure
head p/(ρ g) of its setpoint (the cause, the design review's wording), before the final reason,
which is unchanged. Refusal is rejected (§5): 4c converges with a meaningful answer, and 4e's held
head is finite. 4c, 4d and 4f converge and are unchanged.
"""

import math
import re
import sys
from typing import Any

import pytest
from fluids.constants import g

from opensolve_pipe.models.project import Project
from opensolve_pipe.services.solver import solve_project

from .helpers import assigned_flow, custom_fluid, reservoir
from .test_boundary_head import edge, line

MAX = sys.float_info.max
DISCONNECTED_PRV = (
    "no reservoir or reference node reaches assigned-flow node 'AF1' (takes 0.01 m³/s out of the "
    "network) through open elements, so no steady state carries that flow (an assigned-flow node "
    "fixes a flow, not a pressure; EPANET reports such a part as disconnected); closed around it: "
    "PRV 'V1' (closed by its status rule: a PRV passes no reverse flow, and no flow while the "
    "pressure its outlet side needs is above its setting)"
)
"""1.6.6's whole message of 4a and 4e (design-sl/C sb4.main.out), the final reason after the
note."""
DISCONNECTED_PSV = (
    "no reservoir or reference node reaches assigned-flow node 'AF1' (supplies 0.01 m³/s into the "
    "network) through open elements, so no steady state carries that flow (an assigned-flow node "
    "fixes a flow, not a pressure; EPANET reports such a part as disconnected); closed around it: "
    "PSV 'V1' (closed by its status rule: a PSV passes no reverse flow, and no flow while the "
    "pressure at its inlet would fall below its setting)"
)
"""1.6.6's whole message of 4b."""


def control(valve_type: str, status: str, setpoint: float) -> dict[str, Any]:
    return {
        "type": "valve",
        "id": "V1",
        "name": "V1",
        "elevation": 0.0,
        "valveType": valve_type,
        "status": status,
        "setpoint": setpoint,
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
    }


def prv_before_demand(rho: float, setpoint: float = -1.0e5, status: str = "active") -> Project:
    """R1 (10 m) -> PRV V1 -> AF1 (0.01 m³/s out), in a custom fluid of density ρ."""
    data = line(
        reservoir("R1", level=10.0),
        control("prv", status, setpoint),
        assigned_flow("AF1", 0.01),
        fluid=custom_fluid(rho, 1.0e-3),
    )
    return Project.model_validate(data)


def psv_after_supply(rho: float) -> Project:
    """AF1 (0.01 m³/s in) -> PSV V1 (1e8 Pa(g)) -> R2 (0 m)."""
    data = line(
        assigned_flow("AF1", -0.01),
        control("psv", "active", 1.0e8),
        reservoir("R2", level=0.0),
        fluid=custom_fluid(rho, 1.0e-3),
    )
    return Project.model_validate(data)


def note(kind: str, setpoint: float, rho: float, head: str, solve: str) -> str:
    return (
        f"{kind} 'V1' could not be solved active: the pressure head p/(ρ g) of its setpoint, p = "
        f"{setpoint:g} Pa(g) at ρ = {rho:g} kg/m³, {head}, and the solve with it active diverged "
        f"({solve}); the solve ends with it closed: "
    )


OVERFLOWS = f"is above the largest floating-point number, {MAX:.6g} m, in magnitude"


def test_4a_a_prv_whose_held_head_overflows_is_named_before_the_closed_state() -> None:
    """4a: PRV at −1e5 Pa(g) before an assigned flow, in 5e-305 kg/m³: p/(ρ g) overflows (HEAD:
    the closed state's message alone)."""
    rho = 5.0e-305
    assert math.isinf(-1.0e5 / (rho * g))
    state = solve_project(prv_before_demand(rho))
    assert not state.converged
    solve = (
        "the iteration diverged (non-finite head loss): not a finite number in the law of 'V1' "
        "(held head at a flow of 0.00239 m³/s)"
    )
    expected = note("PRV", -1.0e5, rho, OVERFLOWS, solve) + DISCONNECTED_PRV
    assert state.convergence.message == expected
    [flag] = [f for f in state.flags if f.code == "NOT_CONVERGED"]
    assert flag.details == {}


def test_4b_a_psv_whose_held_head_overflows_is_named_before_the_closed_state() -> None:
    """4b: PSV at 1e8 Pa(g) after a supply, in 5e-302 kg/m³ (HEAD: the closed state's message
    alone)."""
    rho = 5.0e-302
    assert math.isinf(1.0e8 / (rho * g))
    state = solve_project(psv_after_supply(rho))
    assert not state.converged
    solve = (
        "the iteration diverged (non-finite head loss): not a finite number in the law of 'V1' "
        "(held head at a flow of 0.00239 m³/s)"
    )
    expected = note("PSV", 1.0e8, rho, OVERFLOWS, solve) + DISCONNECTED_PSV
    assert state.convergence.message == expected


def test_4e_a_finite_held_head_whose_balance_overflows_is_named_too() -> None:
    """4e: the same PRV at the finite side of the edge, where p/(ρ g) = −1.79769e308 m is finite
    and L2's energy balance at it is not, which no refusal could cover (HEAD: the closed state's
    message alone)."""
    infinite, finite = edge(-1.0e5)
    assert math.isinf(-1.0e5 / (infinite * g))
    head = -1.0e5 / (finite * g)
    assert math.isfinite(head)
    state = solve_project(prv_before_demand(finite))
    assert not state.converged
    message = state.convergence.message
    start = note("PRV", -1.0e5, finite, f"is {head:.6g} m", "")
    prefix, _, _ = start.partition("(); ")
    assert message.startswith(prefix + "(the iteration diverged (non-finite energy balance): "), (
        message
    )
    assert "of 'L2' (an EGL of -1.79769e+308 m at its start, fixed by 'V1'" in message
    assert message.endswith("; the solve ends with it closed: " + DISCONNECTED_PRV)


@pytest.mark.parametrize(
    ("name", "project", "settled", "counts"),
    [
        (
            "4c",
            lambda: Project.model_validate(
                line(
                    reservoir("R1", level=10.0),
                    control("prv", "active", -1.0e5),
                    reservoir("R2", level=0.0),
                    fluid=custom_fluid(5.0e-305, 1.0e-3),
                )
            ),
            "closed",
            (3, 3),
        ),
        ("4d", lambda: prv_before_demand(5.0e-305, 1.0e5), "open", (2, 2)),
        ("4f", lambda: prv_before_demand(5.0e-305, status="failed_open"), "open", (2, 1)),
    ],
)
def test_4c_4d_4f_converge_unchanged(
    name: str, project: Any, settled: str, counts: tuple[int, int]
) -> None:
    """Guards (they pass before the change too): between reservoirs (4c, pinned in
    test_boundary_head), at +1e5 Pa(g) (4d) and failed open (4f), the solve converges as on
    1.6.6, with the same state and counts (design-sl/C sb4.main.out), and no note."""
    state = solve_project(project())
    assert state.converged, (name, state.convergence.message)
    assert state.valve_results["V1"].state == settled
    report = state.convergence
    assert (report.inner_iterations, report.outer_iterations) == counts
    assert report.message == (
        f"converged: {counts[0]} Newton iterations in {counts[1]} outer iteration(s)"
    )


WORD = re.compile(r"\b(inf|nan|infinity)\b", re.IGNORECASE)
STATE_LINES = {
    "4c": (
        "State closed. CLOSED: the head beyond its outlet is at or above the setpoint, H2 = 0 m ≥ "
        f"H_set − Htol, which is below the most negative floating-point number ({-MAX:.6g} m), so "
        "it stays closed (EPANET 2.2 prvstatus)."
    ),
    "4d": (
        "< H_set + Htol, which is above the largest floating-point number "
        f"({MAX:.6g} m), and Q = 0.01 m³/s ≥ −Qtol = "
    ),
}
"""The state line of V1 in each, the bound that is not a finite number said in words (1.6.6:
'H_set − Htol = -inf m' and 'H_set + Htol = inf m')."""


@pytest.mark.parametrize(
    ("name", "project", "setpoint"),
    [
        (
            "4c",
            lambda: Project.model_validate(
                line(
                    reservoir("R1", level=10.0),
                    control("prv", "active", -1.0e5),
                    reservoir("R2", level=0.0),
                    fluid=custom_fluid(5.0e-305, 1.0e-3),
                )
            ),
            -1.0e5,
        ),
        ("4d", lambda: prv_before_demand(5.0e-305, 1.0e5), 1.0e5),
    ],
)
def test_4c_4d_the_trace_says_the_held_head_overflows_in_words(
    name: str, project: Any, setpoint: float
) -> None:
    """No text prints 'inf' (CLAUDE.md D10; proposal solver-limits.md §5): 4c and 4d converge
    with an active PRV whose setpoint head H_set = z + p/(ρ g) + v²/(2g) is not a finite number,
    and on 1.6.6 V1's trace stated its status rule with 'H_set − Htol = -inf m' (4c) and
    'H_set + Htol = inf m' (4d), and dropped the H_set row without a word (slice C's
    measurement). The bound is now said in words, and a note says why H_set has no value."""
    rho = 5.0e-305
    assert math.isinf(setpoint / (rho * g))
    state = solve_project(project())
    assert state.converged, state.convergence.message
    text = state.model_dump_json()
    assert not WORD.search(text), WORD.findall(text)
    trace = state.trace.elements["V1"]
    assert "Setpoint head H_set" not in [v.name for v in trace.intermediates]
    assert (
        "The setpoint head H_set = z + p_set/(ρ g) + v²/(2g) is not a finite number, so it has no "
        f"value here: the pressure head p/(ρ g) of its setpoint, p = {setpoint:g} Pa(g) at ρ = "
        f"{rho:g} kg/m³, {OVERFLOWS}."
    ) in trace.notes
    [line_note] = [n for n in trace.notes if n.startswith("State ")]
    assert STATE_LINES[name] in line_note, line_note
