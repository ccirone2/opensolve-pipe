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

import numpy as np
import pytest
from fluids.constants import g

from opensolve_pipe.models.project import Project
from opensolve_pipe.services.solver import solve_project

from .helpers import (
    assigned_flow,
    connection,
    custom_fluid,
    custom_pipe,
    plug,
    project_dict,
    reservoir,
    tee,
)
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


# --------------------------------------------------------------------------- the slice's review


@pytest.mark.parametrize(
    ("rho", "setpoint", "named"),
    [
        (998.0, 1.0e5, False),  # p/(ρ g) = 10.2 m: the velocity head at a runaway flow overflowed
        (5.0e-305, -1.0e5, True),  # 4a's premise: p/(ρ g) is not a finite number
        (4.0e5 / g / MAX, -1.0e5, False),  # p/(ρ g) = −DBL_MAX/4, finite, below half of it
    ],
)
@pytest.mark.parametrize("path", ["held head", "balance"])
def test_a_valve_is_named_only_where_its_setpoints_pressure_head_can_be_why(
    rho: float, setpoint: float, named: bool, path: str
) -> None:
    """The slice's review, C2-3 and F5: the note blames the pressure head p/(ρ g) of the setpoint,
    which is the cause only where that head is not a finite number or exceeds half the largest
    double in magnitude: |a − b| ≤ |a| + |b|, so a sum or difference of two heads overflows only
    if one of them exceeds half the largest double, and below that the overflow came from another
    term, the velocity head v²/(2g) at a flow that ran away (fuzz seeds 34 and 211 of the
    review, at 9.3e185 and 1.9e203 m³/s, named a PSV at 5.1088 m and a PRV at 20.4352 m; HEAD:
    named whatever the head). The solve's result is built by hand, as the loop reads it: V1's
    held head not a finite number at a flow of 1.08e182 m³/s ('held head'), or the balance of the
    pipe after it, its start fixed by V1, not one ('balance'). 4e (−1.79769e308 m) is named by
    ``test_4e_a_finite_held_head_whose_balance_overflows_is_named_too``."""
    from opensolve_pipe.services.fluids import fluid_properties
    from opensolve_pipe.services.solver.builder import build_network
    from opensolve_pipe.services.solver.gga import GgaResult, NonFiniteBalance, NonFiniteLaw
    from opensolve_pipe.services.solver.status import _held_heads_diverged, initial_controls

    head = setpoint / (rho * g)
    assert (not math.isfinite(head) or abs(head) > MAX / 2.0) is named
    project = prv_before_demand(rho, setpoint)
    built = build_network(project, fluid_properties(project.fluid))
    controls = initial_controls(built)
    assert controls["V1"].status.value == "active"
    laws = [NonFiniteLaw(link=0, element_id="V1", flow=1.08e182, value="held head")]
    balances = [
        NonFiniteBalance(
            link=1,
            element_id="L2",
            flow=1.08e182,
            loss=MAX,
            start_head=-MAX,
            end_head=-MAX,
            start_holder="V1",
        )
    ]
    result = GgaResult(
        heads=np.zeros(1),
        flows=np.zeros(1),
        iterations=3,
        converged=False,
        max_continuity=0.0,
        max_continuity_node=None,
        max_energy=0.0,
        max_energy_link=None,
        message="the iteration diverged",
        nonfinite_laws=laws if path == "held head" else [],
        nonfinite_balances=balances if path == "balance" else [],
    )
    assert (_held_heads_diverged(built, controls, result) == ["V1"]) is named


def _fuzz_control(cid: str, kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "type": "valve",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "valveType": kind,
        "status": "active",
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
        **fields,
    }


def _gate(cid: str, cv: float) -> dict[str, Any]:
    return _fuzz_control(cid, "gate", resistance={"kind": "Cv", "value": cv})


def _pipes(length: float) -> list[dict[str, Any]]:
    return [custom_pipe(length, 0.1, 4.5e-5)]


def _wired(components: list[dict[str, Any]], links: str) -> Project:
    """A network of the review's fuzz generator written out: ``links`` one connection a line,
    'id from.port to.port length', 0.1 m pipes of 4.5e-5 m roughness, water at 998 kg/m³ and
    1 mPa·s, Maximum iterations 100."""
    conns = []
    for row in links.strip().splitlines():
        cid, a, b, length = row.split()
        conns.append(
            connection(cid, tuple(a.split(".")), tuple(b.split(".")), pipes=_pipes(float(length)))
        )
    return Project.model_validate(
        project_dict(components, conns, fluid=custom_fluid(998.0, 1.0e-3), max_iterations=100)
    )


def fuzz_211() -> Project:
    """The review's fuzz seed 211: a PRV (2e5 Pa(g)) beyond a nearly closed gate, with gates, check
    valves, a PSV, two FCVs, assigned flows and a reservoir beyond it."""
    return _wired(
        [
            reservoir("R1", level=20.0),
            _gate("V1", 1.0e-9),
            _fuzz_control("X1", "check", crackingPressure=0.0),
            _fuzz_control("X3", "prv", setpoint=2.0e5),
            tee("T5"),
            _gate("X7", 1.0e-6),
            _gate("X9", 50.0),
            tee("T11"),
            _gate("X13", 1.0e-6),
            _fuzz_control("X15", "fcv", setpoint=0.001),
            assigned_flow("E17", 0.005),
            reservoir("E19", level=25.0),
            _fuzz_control("X21", "check", crackingPressure=1.0e4),
            _fuzz_control("X23", "check", crackingPressure=0.0),
            tee("T25"),
            _fuzz_control("X27", "psv", setpoint=1.0e4),
            assigned_flow("E29", 0.001),
            _fuzz_control("X31", "fcv", setpoint=0.001),
            assigned_flow("E33", 0.02),
        ],
        """
        L0 R1.port_1 V1.inlet 10
        L2 V1.outlet X1.outlet 1
        L4 X1.inlet X3.inlet 10
        L6 X3.outlet T5.run_inlet 10
        L8 T5.run_outlet X7.inlet 10
        L10 X7.outlet X9.inlet 1
        L12 X9.outlet T11.run_inlet 10
        L14 T11.run_outlet X13.inlet 10
        L16 X13.outlet X15.inlet 10
        L18 X15.outlet E17.port_1 10
        L20 T11.branch E19.port_1 10
        L22 T5.branch X21.inlet 10
        L24 X21.outlet X23.outlet 1
        L26 X23.inlet T25.run_inlet 10
        L28 T25.run_outlet X27.inlet 10
        L30 X27.outlet E29.port_1 10
        L32 T25.branch X31.inlet 10
        L34 X31.outlet E33.port_1 10
        """,
    )


def fuzz_34() -> Project:
    """The review's fuzz seed 34: a PSV (5e4 Pa(g)) and a PRV (1e4 Pa(g)) beyond a nearly closed
    gate, with check valves, an FCV, assigned flows, a plug and a reservoir beyond it."""
    return _wired(
        [
            reservoir("R1", level=20.0),
            _gate("V1", 1.0e-9),
            _fuzz_control("X1", "check", crackingPressure=0.0),
            _fuzz_control("X3", "psv", setpoint=5.0e4),
            tee("T5"),
            _fuzz_control("X7", "prv", setpoint=1.0e4),
            tee("T9"),
            _fuzz_control("X11", "fcv", setpoint=0.001),
            assigned_flow("E13", -0.001),
            plug("E15"),
            _gate("X17", 1.0e-6),
            _fuzz_control("X19", "check", crackingPressure=0.0),
            tee("T21"),
            _fuzz_control("X23", "check", crackingPressure=0.0),
            reservoir("E25", level=25.0),
            assigned_flow("E27", -0.001),
        ],
        """
        L0 R1.port_1 V1.inlet 10
        L2 V1.outlet X1.inlet 1
        L4 X1.outlet X3.inlet 1
        L6 X3.outlet T5.run_inlet 10
        L8 T5.run_outlet X7.inlet 1
        L10 X7.outlet T9.run_inlet 10
        L12 T9.run_outlet X11.inlet 1
        L14 X11.outlet E13.port_1 10
        L16 T9.branch E15.port_1 10
        L18 T5.branch X17.inlet 10
        L20 X17.outlet X19.outlet 10
        L22 X19.inlet T21.run_inlet 10
        L24 T21.run_outlet X23.outlet 1
        L26 X23.inlet E25.port_1 10
        L28 T21.branch E27.port_1 10
        """,
    )


@pytest.mark.parametrize("network", [fuzz_211, fuzz_34], ids=["seed-211", "seed-34"])
def test_a_runaway_velocity_head_names_no_setpoint(network: Any) -> None:
    """The slice's review, C2-3 and F5, end to end: in the review's fuzz seeds 211 and 34 a PRV's
    or PSV's held head stopped being a finite number only through its velocity head at a flow that
    ran away (1.9e203 and 9.3e185 m³/s), its setpoint's pressure head being 20.4352 m and 5.1088
    m, and the note put that head first as if it were the cause, before 1.6.6's own message (seed
    211 without any run again). The message is now the one without the note, 1.6.6's own path
    (``first_run``), and seed 211's begins with its own reason, the FCV's (HEAD: "PRV 'X3' could
    not be solved active: …" and "PSV 'X3' could not be solved active: …")."""
    from .test_bridge_steps import first_run

    project = network()
    state = solve_project(project)
    assert not state.converged
    message = state.convergence.message
    assert "could not be solved active" not in message, message[:300]
    assert message == first_run(project).message
    if network is fuzz_211:
        assert message.startswith("in these statuses only FCV 'X15' can connect"), message[:300]
