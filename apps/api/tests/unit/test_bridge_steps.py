"""A nearly closed valve before a dead end or an assigned flow: the solve again with bridge steps
(proposal solver-limits.md §5 SB-1, with the design review's four changes; method 1.6.7).

GGA's Schur matrix adds a nearly closed valve's weight 1/(dh/dQ) into the far node's diagonal
beside pipe weights 10¹⁶ or more times larger. Lost in rounding, the far part's rows are an
ungrounded Laplacian in floating point and SuperLU finds the step singular (``test_singular_step``
names the lost weights), though the steady state is determined: the far part's flows follow from
its own continuity (0 before a dead end, the assigned flow before an assigned-flow node) and its
head from the valve's own law. Where the outer loop ends not converged and an inner solve met a
singular step on which a bridge step is available, it runs again taking bridge steps: every
dangling bridge cut (Tarjan's bridges from the ground, every fixed or held head one node), each
far part's flow from its own continuity and its head from the bridge's own law at its new flow.

Expected values are closed forms, never the solver's: Darcy-Weisbach with fluids' Colebrook
factor (``fluids.friction.Clamond``, D1, D8) on the pipes, h = c Q|Q| on the valves, c from
``fluids.fittings.Cv_to_K`` (D9). The heads are compared within the solver's own stop test summed
along the path from the reservoir (``energy_tolerances``: ENERGY_TOL + 4ε × the largest of a
link's end heads and its loss, TSD §5.2), doubled in its round-off term for the closed form's own
evaluation (a few units in the last place of each term), and the flows within the continuity
stop test (CONTINUITY_RTOL × the largest flow + CONTINUITY_ATOL at each node on the path).
"""

import math
import re
from fractions import Fraction
from typing import Any

import fluids.fittings
import fluids.friction
import numpy as np
import pytest
import scipy.sparse as sp
from fluids.constants import g

from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.gga import (
    CONTINUITY_ATOL,
    CONTINUITY_RTOL,
    ENERGY_ROUNDOFF,
    ENERGY_TOL,
)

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
from .test_singular_step import (
    C_STAR,
    EPS,
    MU,
    RHO,
    SINGULAR,
    bridge,
    c_of,
    cv_of,
    floating_section,
    plugged_branch,
    series,
    valve,
)
from .test_singular_step import pipes as pipe_list

D = 0.1
LEVEL = 10.0
"""m: R1's level in every network here."""


def pipe_loss(q: float, length: float = 10.0, d: float = D) -> float:
    """Darcy-Weisbach h = f L/D v|v|/(2g), f from fluids' Colebrook (``Clamond``; D1, D8), in the
    suite's water (998 kg/m³, 1 mPa·s) and roughness (4.5e-5 m). Turbulent at every flow used
    here (Re ≥ 1.2e5)."""
    if q == 0.0:
        return 0.0
    area = math.pi * d * d / 4.0
    v = q / area
    reynolds = RHO * abs(v) * d / MU
    assert reynolds > 4000.0
    f = float(fluids.friction.Clamond(reynolds, EPS / d))
    return f * length / d * v * abs(v) / (2.0 * g)


def valve_loss(cv: float, q: float, d: float = D) -> float:
    """h = c Q|Q|, c = K/(2 g A²), K from fluids' Cv_to_K on the valve's port diameter (D9)."""
    area = math.pi * d * d / 4.0
    c = float(fluids.fittings.Cv_to_K(cv, d)) / (2.0 * g * area * area)
    return c * q * abs(q)


def allowance(*values: float) -> float:
    """One link's share of the head comparison: the stop test's tolerance on it (ENERGY_TOL +
    4ε × the largest of its end heads and its loss), its round-off term doubled for the closed
    form's own evaluation (module docstring)."""
    return ENERGY_TOL + 2.0 * ENERGY_ROUNDOFF * max(abs(v) for v in values)


def flow_bound(q: float, nodes: int) -> float:
    """The continuity stop test summed over ``nodes`` nodes, at a largest flow q."""
    return nodes * (CONTINUITY_RTOL * abs(q) + CONTINUITY_ATOL)


def egl(state: SolvedState, port: str) -> float:
    return state.node_results[port].egl


def first_run(project: Project) -> solver_status.OuterLoopResult:
    """The outer loop without its re-run (``run_outer_loop`` with bridge steps neither taken nor
    re-run, as a run nested in another solve runs): the run of method 1.6.7 before slice C."""
    from opensolve_pipe.services.solver.gga import BridgeSteps

    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    return solver_status.run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        bridges=BridgeSteps(take=False),
    )


def solved_loop(project: Project) -> solver_status.OuterLoopResult:
    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    return solver_status.run_outer_loop(
        built, tolerance=options.tolerance, max_iterations=options.max_iterations
    )


def wide_valve_to_plug(cv: float) -> Project:
    """R1 (10 m) -> 10 m of 1 m pipe -> a gate valve on 1 m ports -> 1 m of 1 m pipe -> a plug:
    the design's 1 m valve, whose first step is singular at Cv 0.025 (iteration 3 on main)."""
    v1 = {
        **valve("V1", cv),
        "ports": [{"id": "inlet", "nominalSize": 1.0}, {"id": "outlet", "nominalSize": 1.0}],
    }
    data = project_dict(
        [reservoir("R1", level=LEVEL), v1, plug("AF1")],
        [
            connection(
                "L1", ("R1", "port_1"), ("V1", "inlet"), pipes=[custom_pipe(10.0, 1.0, EPS)]
            ),
            connection(
                "L2", ("V1", "outlet"), ("AF1", "port_1"), pipes=[custom_pipe(1.0, 1.0, EPS)]
            ),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


def parallel_pair(cv_a: float, cv_b: float, end: str = "af") -> Project:
    """VA and VB in parallel from R1 into an ideal tee that feeds AF1 (0.01 m³/s out) or a plug:
    neither alone joins the tee to R1, both together do (a 2-edge cut, not a bridge)."""
    far = assigned_flow("AF1", 0.01) if end == "af" else plug("AF1")
    data = project_dict(
        [
            reservoir("R1", level=LEVEL, ports=("port_1", "port_2")),
            valve("VA", cv_a),
            valve("VB", cv_b),
            tee("T1"),
            far,
        ],
        [
            connection("L1", ("R1", "port_1"), ("VA", "inlet"), pipes=pipe_list()),
            connection("L2", ("VA", "outlet"), ("T1", "run_inlet"), pipes=pipe_list()),
            connection("L3", ("R1", "port_2"), ("VB", "inlet"), pipes=pipe_list()),
            connection("L4", ("VB", "outlet"), ("T1", "branch"), pipes=pipe_list()),
            connection("L5", ("T1", "run_outlet"), ("AF1", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


def _control(cid: str, valve_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "type": "valve",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "valveType": valve_type,
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
        **fields,
    }


def reversed_check_beyond(cv: float) -> Project:
    """R1 -> V1 -> a check valve facing R1 (active, cracking at 0 Pa) -> AF1 (0.01 m³/s out): no
    steady state, since the check valve passes no flow towards AF1 (the design review's
    check_far_rev)."""
    data = project_dict(
        [
            reservoir("R1", level=LEVEL),
            valve("V1", cv),
            _control("CV", "check", crackingPressure=0.0, status="active"),
            assigned_flow("AF1", 0.01),
        ],
        [
            connection("L1", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L2", ("V1", "outlet"), ("CV", "outlet"), pipes=pipe_list()),
            connection("L3", ("CV", "inlet"), ("AF1", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


def psv_beyond(cv: float) -> Project:
    """R1 -> V1 -> an active PSV (1e5 Pa(g)) -> AF1 (0.01 m³/s out): no steady state, since the
    PSV passes no flow while its inlet would fall below its setting (the design review's
    psv_far)."""
    data = project_dict(
        [
            reservoir("R1", level=LEVEL),
            valve("V1", cv),
            _control("PS", "psv", status="active", setpoint=1.0e5),
            assigned_flow("AF1", 0.01),
        ],
        [
            connection("L1", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L2", ("V1", "outlet"), ("PS", "inlet"), pipes=pipe_list()),
            connection("L3", ("PS", "outlet"), ("AF1", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


# --------------------------------------------------------------------------- the closed forms


def test_a_nearly_closed_valve_before_an_assigned_flow_converges_to_the_closed_form() -> None:
    """R1 (10 m) -> L1 -> V1 (Cv 1e-6, c ≈ 1.77e20 s²/m⁵, far past the first step's threshold
    c*) -> L2 -> AF1 (0.01 m³/s out). Every link carries the assigned flow; V1:inlet lies L1's
    loss below R1, V1:outlet c Q² below it (about 1.8e16 m: the head such a valve needs, which
    the user sees flagged below vapour pressure), AF1 L2's loss below that (HEAD: not converged,
    the singular step naming V1)."""
    cv = 1.0e-6
    assert c_of(cv) > C_STAR
    state = solve_project(bridge(cv, "af"))
    assert state.converged, state.convergence.message
    q = 0.01
    for cid in ("L1", "L2"):
        assert state.link_results[cid].flow == pytest.approx(q, abs=flow_bound(q, 4))
    assert state.valve_results["V1"].flow == pytest.approx(q, abs=flow_bound(q, 4))
    q_l1, q_v, q_l2 = (
        state.link_results["L1"].flow,
        state.valve_results["V1"].flow,
        state.link_results["L2"].flow,
    )
    h_in = LEVEL - pipe_loss(q_l1)
    h_out = h_in - valve_loss(cv, q_v)
    h_af = h_out - pipe_loss(q_l2)
    tol = allowance(LEVEL, h_in)
    assert egl(state, "V1:inlet") == pytest.approx(h_in, abs=tol)
    tol += allowance(h_in, h_out)
    assert egl(state, "V1:outlet") == pytest.approx(h_out, abs=tol)
    tol += allowance(h_out, h_af)
    assert egl(state, "AF1:port_1") == pytest.approx(h_af, abs=tol)


@pytest.mark.parametrize("cv", [1.0e-6, 9.06e-6, 4.204263096004469e-6, 1.0e-12])
def test_a_nearly_closed_valve_before_a_plug_has_no_flow_and_the_reservoirs_head(cv: float) -> None:
    """The same valve before a plug: no flow anywhere (a dead end, exactly 0 by topology) and every
    EGL the reservoir's 10 m. Cv 1e-6 and 1e-12 are singular in the first Newton iteration,
    9.06e-6 in the fifth, 4.204263096004469e-6 (c = 1e19 s²/m⁵) on the plain message, where no
    lost weight is named (HEAD: not converged, each)."""
    state = solve_project(bridge(cv, "plug"))
    assert state.converged, state.convergence.message
    assert all(r.flow == 0.0 for r in state.link_results.values())
    assert state.valve_results["V1"].flow == 0.0
    path = ["R1:port_1", "V1:inlet", "V1:outlet", "AF1:port_1"]
    tol = 0.0
    for port in path:
        assert egl(state, port) == pytest.approx(LEVEL, abs=tol or ENERGY_TOL), port
        tol += allowance(LEVEL)


def test_a_one_metre_valve_before_a_plug_has_no_flow_and_the_reservoirs_head() -> None:
    """The design's wide valve: 1 m ports at Cv 0.025 before 1 m of 1 m pipe and a plug, its
    step singular in Newton iteration 3 on main: no flow and 10 m everywhere (HEAD: not
    converged)."""
    state = solve_project(wide_valve_to_plug(0.025))
    assert state.converged, state.convergence.message
    assert all(r.flow == 0.0 for r in state.link_results.values())
    tol = 0.0
    for port in ("R1:port_1", "V1:inlet", "V1:outlet", "AF1:port_1"):
        assert egl(state, port) == pytest.approx(LEVEL, abs=tol or ENERGY_TOL), port
        tol += allowance(LEVEL)


def test_two_nearly_closed_valves_in_series_converge_to_the_closed_form() -> None:
    """R1 -> L1 -> V1 -> L2 -> V2 -> L3 -> AF1 (0.01 m³/s out), both valves at Cv 1e-6 (HEAD:
    not converged, both named): every link carries the assigned flow, and each head lies below
    the one before by its link's loss."""
    cv = 1.0e-6
    state = solve_project(series(cv, cv))
    assert state.converged, state.convergence.message
    q = 0.01
    flows = {cid: r.flow for cid, r in state.link_results.items()}
    flows |= {cid: r.flow for cid, r in state.valve_results.items()}
    for cid in ("L1", "V1", "L2", "V2", "L3"):
        assert flows[cid] == pytest.approx(q, abs=flow_bound(q, 6)), cid
    steps = [
        ("V1:inlet", pipe_loss(flows["L1"])),
        ("V1:outlet", valve_loss(cv, flows["V1"])),
        ("V2:inlet", pipe_loss(flows["L2"])),
        ("V2:outlet", valve_loss(cv, flows["V2"])),
        ("AF1:port_1", pipe_loss(flows["L3"])),
    ]
    head, tol = LEVEL, 0.0
    for port, loss in steps:
        below = head - loss
        tol += allowance(head, below, loss)
        assert egl(state, port) == pytest.approx(below, abs=tol), port
        head = below


def test_a_plugged_branch_beyond_a_nearly_closed_valve_converges_to_the_closed_form() -> None:
    """``plugged_branch`` at Cv 1e-6 (HEAD: not converged, V1 and V2 named): L1, V1, L2 and L3
    carry AF1's flow; the plugged branch L4, V2, L5 carries none, exactly; the ideal tee's ports
    share one head, and the plugged branch sits at it."""
    cv = 1.0e-6
    state = solve_project(plugged_branch(cv))
    assert state.converged, state.convergence.message
    q = 0.01
    links = state.link_results
    for cid in ("L1", "L2", "L3"):
        assert links[cid].flow == pytest.approx(q, abs=flow_bound(q, 7)), cid
    assert links["L4"].flow == links["L5"].flow == state.valve_results["V2"].flow == 0.0
    h_in = LEVEL - pipe_loss(links["L1"].flow)
    h_out = h_in - valve_loss(cv, state.valve_results["V1"].flow)
    h_tee = h_out - pipe_loss(links["L2"].flow)
    h_af = h_tee - pipe_loss(links["L3"].flow)
    tol = allowance(LEVEL, h_in)
    assert egl(state, "V1:inlet") == pytest.approx(h_in, abs=tol)
    tol += allowance(h_in, h_out)
    assert egl(state, "V1:outlet") == pytest.approx(h_out, abs=tol)
    tol += allowance(h_out, h_tee)
    for port in ("T1:run_inlet", "T1:run_outlet", "T1:branch"):
        assert egl(state, port) == pytest.approx(h_tee, abs=tol), port
    for port in ("V2:inlet", "V2:outlet", "PL:port_1"):
        assert egl(state, port) == pytest.approx(h_tee, abs=tol + 3 * allowance(h_tee)), port
    tol += allowance(h_tee, h_af)
    assert egl(state, "AF1:port_1") == pytest.approx(h_af, abs=tol)


def test_a_nearly_closed_valve_in_a_floating_section_converges_to_the_closed_form() -> None:
    """``floating_section`` at 100 c* (HEAD: not converged, V9 named in the held level's words):
    behind the isolated V1, S1 supplies 0.01 m³/s and D1 takes it through V9, so P3 carries it
    from S1 into the tee, P4, V9 and P5 carry it on, and P1 and P0 none. The section's level is
    arbitrary (its first node, V1:outlet, held at 0 m); its head losses are not: each link's is
    its own law at its flow, within the stop test at the heads of its ends, within a metre of 0
    m on P3 and P4, and about c Q² below it on P5 (where a head loss of 0.16 m is below one unit
    in the last place of the heads, 64 m at 3e17 m)."""
    cv = cv_of(100.0 * C_STAR)
    state = solve_project(floating_section(cv))
    assert state.converged, state.convergence.message
    q = 0.01
    links = state.link_results
    assert links["P3"].flow == pytest.approx(-q, abs=flow_bound(q, 6))
    for cid in ("P4", "P5"):
        assert links[cid].flow == pytest.approx(q, abs=flow_bound(q, 6)), cid
    assert links["P0"].flow == 0.0
    assert links["P1"].flow == pytest.approx(0.0, abs=flow_bound(q, 6))
    v9 = state.valve_results["V9"]
    assert v9.flow == pytest.approx(q, abs=flow_bound(q, 6))
    h_v9 = valve_loss(cv, v9.flow)
    assert v9.head_loss == pytest.approx(h_v9, abs=allowance(h_v9))
    for cid, ends in (("P3", 1.0), ("P4", 1.0), ("P5", h_v9)):
        loss = pipe_loss(links[cid].flow)
        assert links[cid].head_loss == pytest.approx(loss, abs=allowance(ends, loss)), cid


# --------------------------------------------------------------------------- still failing


def test_two_nearly_closed_valves_in_parallel_into_one_dead_part_still_fail_and_are_named() -> None:
    """A 2-edge cut, not a bridge (proposal §5, Later): neither valve alone joins the tee to R1,
    so no bridge step reaches it, and the solve still ends on the singular step naming both
    (``test_singular_step``'s plural form), with the counts of every run."""
    state = solve_project(parallel_pair(1.0e-7, 1.0e-7))
    assert not state.converged
    [flag] = [f for f in state.flags if f.code == "NOT_CONVERGED"]
    assert flag.details["singularStepAt"] == "VA, VB"
    assert state.convergence.message.startswith(SINGULAR)
    assert "the weights 1/(dh/dQ) of 'VA'" in state.convergence.message


@pytest.mark.parametrize("c", [1.0e240, 1.0e274])
def test_a_plugged_branch_at_the_largest_coefficients_still_fails_named(c: float) -> None:
    """Recorded, not fixed (proposal §5): ``plugged_branch`` with both valves at c = 1e240 and
    1e274 s²/m⁵ (2 of 141 values from 1e20 to 1e300 in the design review) still ends on the
    singular step naming both lost weights, as on HEAD. The re-run's own iterate runs away (to
    flows of 9.0e186 and 9.4e220 m³/s in its pipes, a failed inner solve, not a reason of the
    network's), so the first run's message stands bit for bit, with both runs' counts."""
    project = plugged_branch(cv_of(c))
    outcome = solved_loop(project)
    assert not outcome.converged
    assert outcome.bridge_rerun == "first_stands"
    first = first_run(project)
    assert outcome.message == first.message
    assert outcome.message.startswith(
        f"{SINGULAR}: in Newton iteration 1, at the starting flows, the weights 1/(dh/dQ) of 'V1' "
    ), outcome.message
    state = solve_project(project)
    assert state.convergence.message == first.message
    [flag] = [f for f in state.flags if f.code == "NOT_CONVERGED"]
    assert flag.details["singularStepAt"] == "V1, V2"
    assert flag.details["singularStepCoefficient"] == pytest.approx(c, rel=1e-9)


# --------------------------------------------------------------------------- which answer stands


@pytest.mark.parametrize(
    ("network", "closed_by"),
    [(reversed_check_beyond, "check valve 'CV'"), (psv_beyond, "PSV 'PS'")],
)
def test_a_failed_rerun_whose_reason_differs_reports_its_own_message(
    network: Any, closed_by: str
) -> None:
    """The design review's change (1): with no steady state beyond V1, the first run ends on the
    singular step blaming V1, which isolating V1 would not mend; the re-run's bridge steps reach
    the true reason, no reservoir reaching AF1 with the element its rule closed around it, and
    that message stands, with the counts of both runs (HEAD: the singular step naming V1)."""
    project = network(1.0e-6)
    first = first_run(project)
    assert not first.converged
    assert first.message.startswith(SINGULAR)
    assert "of 'V1'" in first.message
    state = solve_project(project)
    assert not state.converged
    message = state.convergence.message
    assert message.startswith(
        "no reservoir or reference node reaches assigned-flow node 'AF1' (takes 0.01 m³/s out "
        "of the network)"
    ), message
    assert f"closed around it: {closed_by}" in message
    assert not message.startswith(SINGULAR)
    assert state.convergence.inner_iterations > first.inner_iterations
    assert state.convergence.outer_iterations > first.outer_iterations


def test_a_failed_rerun_that_ends_on_a_singular_step_too_keeps_the_first_message_bit_for_bit() -> (
    None
):
    """Where the re-run also ends on a singular step (the parallel pair, whose first run takes a
    bridge step's place once), the first run's message stands bit for bit, with every Newton and
    outer iteration of both runs counted (review H2; the design review's change (3))."""
    project = parallel_pair(1.0e-7, 1.0e-7)
    first = first_run(project)
    outcome = solved_loop(project)
    assert not outcome.converged
    assert outcome.message == first.message
    assert outcome.bridge_rerun == "first_stands"
    assert outcome.inner_iterations > first.inner_iterations
    assert outcome.outer_iterations > first.outer_iterations
    assert outcome.oscillating_components == first.oscillating_components


def test_the_counts_include_both_runs() -> None:
    """A re-run that converges counts the first run's Newton and outer iterations too (review H2):
    the result's counts are the sum, and the convergence message says so."""
    from opensolve_pipe.services.solver.gga import BridgeSteps

    project = bridge(1.0e-6, "af")
    first = first_run(project)
    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    again = solver_status.run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        bridges=BridgeSteps(take=True),
    )
    assert again.converged
    outcome = solved_loop(project)
    assert outcome.converged
    assert outcome.bridge_rerun == "converged"
    assert outcome.inner_iterations == first.inner_iterations + again.inner_iterations
    assert outcome.outer_iterations == first.outer_iterations + again.outer_iterations
    assert outcome.message == (
        f"converged: {outcome.inner_iterations} Newton iterations in "
        f"{outcome.outer_iterations} outer iteration(s)"
    )


def test_a_solve_that_converges_runs_once_and_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every solve that converges today is bit-identical by construction: its first run is today's
    path, and nothing runs again (a guard; it passes before the change too, with no re-run to
    count)."""
    calls: list[Any] = []
    real = solver_status._outer_loop

    def watched(built: Any, **kwargs: Any) -> Any:
        calls.append(kwargs.get("bridges"))
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    state = solve_project(bridge(1.0e-3, "af"))
    assert state.converged
    assert state.convergence.message.startswith("converged: ")
    assert calls
    assert all(bridges is None or not bridges.take for bridges in calls)


def test_the_rerun_wraps_the_whole_chain_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The order of the runs (``run_outer_loop``'s docstring; the design review's cross-cutting
    point 3): every run of the chain (the search run, 1.6.6's loop, 1.6.5's) without bridge steps
    comes first, then the re-run starts the chain again from its first run, with the search, every
    inner solve of it taking bridge steps."""
    runs: list[tuple[bool, bool]] = []
    real = solver_status._outer_loop

    def watched(built: Any, **kwargs: Any) -> Any:
        runs.append((kwargs["bridges"].take, kwargs["searches"] is not None))
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    assert solve_project(bridge(1.0e-6, "af")).converged
    takes = [take for take, _ in runs]
    assert takes == sorted(takes)  # every run without bridge steps before every run with them
    assert takes.count(True) >= 1
    assert runs[takes.index(True)] == (True, True)  # the re-run starts with the search run


# --------------------------------------------------------------------------- the budget


def test_a_rerun_stopped_by_the_deadline_leaves_the_first_runs_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The design review's change (4): the solver checks the request's deadline at every outer
    and Newton iteration (budget.py). A re-run that runs out of it stops there, and the first
    run's not-converged answer stands as it is, never a deadline error in its place (here the
    re-run's loop raises at once)."""
    from opensolve_pipe.services.solver.budget import SolveDeadlineError

    project = bridge(1.0e-6, "af")
    first = first_run(project)
    real = solver_status._outer_loop

    def out_of_time(built: Any, **kwargs: Any) -> Any:
        if kwargs["bridges"].take:
            raise SolveDeadlineError("the request's time budget of 45 s ran out")
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", out_of_time)
    outcome = solved_loop(project)
    assert not outcome.converged
    assert outcome.message == first.message
    assert (outcome.inner_iterations, outcome.outer_iterations) == (
        first.inner_iterations,
        first.outer_iterations,
    )
    assert outcome.bridge_rerun == "out_of_time"


def test_a_cancelled_rerun_is_not_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the deadline leaves the first run's answer: a client that has gone cancels the work."""
    from opensolve_pipe.services.solver.budget import SolveCancelledError

    real = solver_status._outer_loop

    def cancelled(built: Any, **kwargs: Any) -> Any:
        if kwargs["bridges"].take:
            raise SolveCancelledError("the client disconnected")
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", cancelled)
    with pytest.raises(SolveCancelledError):
        solved_loop(bridge(1.0e-6, "af"))


# --------------------------------------------------------------------------- traceability


def test_the_methods_summary_says_the_network_was_solved_again_with_bridge_steps() -> None:
    """D10: a converged re-run's methods summary says how its answer was reached; a solve with no
    re-run says nothing of it."""
    bridged = solve_project(bridge(1.0e-6, "af"))
    items = [i for s in bridged.trace.methods.sections for i in s.items]
    [item] = [i for i in items if "bridge step" in i]
    assert "singular" in item
    assert not re.search(r"\b(inf|nan)\b", item, re.IGNORECASE)
    plain = solve_project(bridge(1.0e-3, "af"))
    assert not [i for s in plain.trace.methods.sections for i in s.items if "bridge step" in i]


# --------------------------------------------------------------------------- the step itself


def test_dangling_bridges_are_found_from_the_ground() -> None:
    """Guard of new code (``gga.dangling_bridges``): Tarjan's bridges of the graph of the head
    columns and the ground, every fixed or held head (column −1) one node. A tree hanging from
    the ground is all bridges; a cycle's links are none; two links between the same columns are
    none (a 2-edge cut); a link with both ends fixed, or both at one column, joins nothing."""
    from opensolve_pipe.services.solver.gga import dangling_bridges

    # ground -0- c0 -1- c1 -2- c2, and c1 -3- c3: a tree, every link a bridge.
    sc = np.array([-1, 0, 1, 1], dtype=np.int64)
    ec = np.array([0, 1, 2, 3], dtype=np.int64)
    assert dangling_bridges(sc, ec, 4) == [0, 1, 2, 3]
    # c0 and c1 joined twice (positions 1 and 2), then c1 -3- c2: only 0 and 3 are bridges.
    sc = np.array([-1, 0, 0, 1], dtype=np.int64)
    ec = np.array([0, 1, 1, 2], dtype=np.int64)
    assert dangling_bridges(sc, ec, 3) == [0, 3]
    # a cycle through the ground: ground -0- c0 -1- c1 -2- ground, and c1 -3- c2 hanging off it.
    sc = np.array([-1, 0, 1, 1], dtype=np.int64)
    ec = np.array([0, 1, -1, 2], dtype=np.int64)
    assert dangling_bridges(sc, ec, 3) == [3]
    # two fixed heads joined (both ends −1) and a link from c0 to itself add nothing.
    sc = np.array([-1, -1, 0], dtype=np.int64)
    ec = np.array([-1, 0, 0], dtype=np.int64)
    assert dangling_bridges(sc, ec, 1) == [1]


@pytest.mark.parametrize("seed", range(20))
def test_the_parts_rows_and_sums_are_found_at_once_and_equal_to_the_bit(seed: int) -> None:
    """Guard of new code (``gga._part_columns``, ``gga._part_sums``): each part's columns, and its
    rows of ``m21`` summed, found for every part at once (one indicator-matrix product) instead
    of part by part. They must equal, to the bit and in the same order, what the part-by-part
    formulas give, ``np.flatnonzero(member == part)`` and ``m21[rows].sum(axis=0)``, its nonzero
    entries in increasing position: the bridge step's flows and heads, and so every answer the
    run again gives, are then unchanged. The entries are drawn from ±1 (the incidence), values
    that do not sum exactly (an active PRV's or PSV's coupling, ``m21``) and values near the
    largest and smallest floating-point numbers, so that a different order of summation would
    show; the parts are random, the ground's part −1 among them."""
    from opensolve_pipe.services.solver.gga import _part_columns, _part_sums

    rng = np.random.default_rng(seed)
    nf, nl = int(rng.integers(1, 60)), int(rng.integers(1, 80))
    values = np.array([1.0, -1.0, 0.1, -1.0 / 3.0, 0.7, 1.0e-300, -3.0e300, 4.0e300, 2.5])
    density = float(rng.uniform(0.02, 0.4))
    mask = rng.random((nf, nl)) < density
    dense = np.where(mask, rng.choice(values, size=(nf, nl)), 0.0)
    m21 = sp.csr_matrix(dense)
    member = rng.integers(-1, max(1, nf // 3), size=nf).astype(np.int64)
    parts = sorted(set(member.tolist()) - {-1})

    columns = _part_columns(member)
    assert sorted(columns) == sorted(set(member.tolist()))
    for part, found in columns.items():
        expected = np.flatnonzero(member == part)
        assert found.tolist() == expected.tolist()

    sums = _part_sums(m21, columns, parts)
    assert list(sums) == parts
    for part in parts:
        total = np.asarray(m21[np.flatnonzero(member == part)].sum(axis=0)).ravel()
        expected_entries = [(int(p), float(total[p])) for p in np.flatnonzero(total != 0.0)]
        found_entries = list(sums[part].items())
        assert [p for p, _ in found_entries] == [p for p, _ in expected_entries]
        # bit patterns, so that -0.0, inf and a last-place difference all show
        assert [np.float64(x).view(np.int64) for _, x in found_entries] == [
            np.float64(x).view(np.int64) for _, x in expected_entries
        ]


class QuadraticLaw:
    """h = c Q|Q|, as a valve's law (D9), for the step's exact solve."""

    def __init__(self, c: float) -> None:
        self.c = c

    def evaluate(self, q: float) -> tuple[float, float]:
        return self.c * q * abs(q), 2.0 * self.c * abs(q)


def _exact_law(c: float, q: Fraction) -> Fraction:
    return Fraction(c) * q * abs(q)


def test_the_bridge_step_is_the_exact_newton_step_with_the_bridges_law_solved_exactly() -> None:
    """Guard of new code (``gga.bridge_step``) against an exact solve in Fractions. Columns: 0
    and 1 joined to the ground by two pipes (a cycle), the valve B (position 2, c = 2⁷⁰) from 0
    to column 2, a pipe (position 3) from 2 to 3, where 0.01 m³/s leaves, and a pipe (position
    4) from 1 to column 4, a dead end. B's weight 1/(2c|q|), 1.4e-19, is lost beside the far
    pipe's, 0.044, at
    column 2, so the Schur matrix's rows for columns 2 and 3 have no weight towards the fixed
    heads on their diagonal (the premise; SuperLU's pivoting decides whether it then reports the
    step singular, as it does in the networks of ``test_singular_step``). The exact
    step: every bridge's flow change from its far part's continuity, the kept links' Newton
    equations, and each bridge's own law at its new flow for the head across it, solved here
    with Fractions; the float step must agree to a few units in the last place."""
    from opensolve_pipe.services.solver.gga import bridge_step

    nf, nl = 5, 7
    sc = np.array([-1, -1, 0, 2, 1, 0, -1], dtype=np.int64)
    ec = np.array([0, 1, 2, 3, 4, 1, 1], dtype=np.int64)
    c_bridge = 2.0**70
    laws = [QuadraticLaw(c) for c in (1.0e3, 2.0e3, c_bridge, 1.5e3, 3.0e3, 2.5e3, 4.0e3)]
    q = np.array([0.012, 0.004, 0.003, 0.0075, 0.0005, 0.001, -0.002])
    h_free = np.array([7.0, 6.5, -1.0e4, -1.1e4, 6.0])
    fixed = 10.0
    rows = np.concatenate([np.flatnonzero(sc >= 0), np.flatnonzero(ec >= 0)])
    cols = np.concatenate([sc[sc >= 0], ec[ec >= 0]])
    vals = np.concatenate([-np.ones(int((sc >= 0).sum())), np.ones(int((ec >= 0).sum()))])
    a12 = sp.csr_matrix((vals, (rows, cols)), shape=(nl, nf))
    m21 = a12.T.tocsr()
    demand = np.array([0.0, 0.0, 0.0, 0.01, 0.0])
    evaluated = [law.evaluate(float(x)) for law, x in zip(laws, q, strict=True)]
    h = np.array([v[0] for v in evaluated])
    slopes = np.array([v[1] for v in evaluated])
    d_inv = 1.0 / slopes
    h0 = np.array([-fixed if s < 0 else 0.0 for s in sc]) + np.array(
        [fixed if e < 0 else 0.0 for e in ec]
    )
    energy = h + a12 @ h_free + h0
    continuity = m21 @ q - demand
    lhs = (m21 @ sp.diags(d_inv) @ a12).tocsc()
    assert lhs[2, 2] == d_inv[3]  # the premise: B's weight is lost from column 2's diagonal

    step = bridge_step(d_inv, sc, ec, nf, m21, a12, continuity, energy, laws, q, h)
    assert step is not None
    dh, dq = step

    # The exact solve of the same equations from the same inputs (energy, continuity, weights).
    # Bridges: B (2), the pipe 2 -> 3 (3) and the pipe 1 -> 4 (4); each far part's continuity
    # fixes its bridge's flow change.
    exact_q = [Fraction(float(x)) for x in q]
    exact_cont = [Fraction(float(x)) for x in continuity]
    exact_e = [Fraction(float(x)) for x in energy]
    exact_w = [Fraction(float(x)) for x in d_inv]
    exact_dq: dict[int, Fraction] = {
        3: -exact_cont[3],  # column 3: its inflow is the pipe 2 -> 3's alone
        2: -(exact_cont[2] + exact_cont[3]),  # columns {2, 3}: B's alone
        4: -exact_cont[4],  # column 4, the dead end: the pipe 1 -> 4's alone
    }

    def kept_dq(p: int, dh0: Fraction, dh1: Fraction) -> Fraction:
        """A kept link's Newton equation: dq = −w (e + dH_end − dH_start)."""
        at = {-1: Fraction(0), 0: dh0, 1: dh1}
        return -exact_w[p] * (exact_e[p] - at[int(sc[p])] + at[int(ec[p])])

    def residual(i: int, dh0: Fraction, dh1: Fraction) -> Fraction:
        """Continuity at column i after the step, linear in dh0 and dh1."""
        total = exact_cont[i]
        for p in range(nl):
            coefficient = int(m21[i, p])
            if coefficient:
                total += coefficient * (exact_dq[p] if p in exact_dq else kept_dq(p, dh0, dh1))
        return total

    zero, one = Fraction(0), Fraction(1)
    base = [residual(i, zero, zero) for i in (0, 1)]
    by_0 = [residual(i, one, zero) - base[k] for k, i in enumerate((0, 1))]
    by_1 = [residual(i, zero, one) - base[k] for k, i in enumerate((0, 1))]
    det = by_0[0] * by_1[1] - by_1[0] * by_0[1]
    dh0 = (-base[0] * by_1[1] + by_1[0] * base[1]) / det
    dh1 = (-by_0[0] * base[1] + base[0] * by_0[1]) / det
    exact_dh = {0: dh0, 1: dh1}
    exact_h_free = [Fraction(float(x)) for x in h_free]

    def far_change(p: int) -> Fraction:
        """A bridge's own law at its new flow: H_start + dH_start − h(q + dq) = H_end + dH_end,
        its far part at its end here."""
        near, far = int(sc[p]), int(ec[p])
        new_loss = _exact_law(laws[p].c, exact_q[p] + exact_dq[p])
        return exact_h_free[near] + exact_dh[near] - new_loss - exact_h_free[far]

    exact_dh[2] = far_change(2)
    exact_dh[3] = far_change(3)
    exact_dh[4] = far_change(4)
    for p in (0, 1, 5, 6):
        exact_dq[p] = kept_dq(p, dh0, dh1)
    # A few units in the last place of the largest term each value is formed from.
    scale = {j: max(abs(float(exact_dh[j])), abs(float(h_free[j])), 1.0) for j in range(nf)}
    for j in range(nf):
        assert abs(dh[j] - float(exact_dh[j])) <= 8 * np.spacing(scale[j]), j
    for p in range(nl):
        assert dq[p] == pytest.approx(float(exact_dq[p]), rel=8 * np.finfo(float).eps), p
