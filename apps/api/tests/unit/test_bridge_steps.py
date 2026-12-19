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

import itertools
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


# --------------------------------------------------------------------------- the slice's review


def prv_coupled(order: tuple[int, ...]) -> Project:
    """R1 (100 m) -> L1 -> PRV PR (active, 1e5 Pa(g)) -> L2 -> V2 (Cv 1e-6) -> L3 -> AF1 (0.001
    m³/s out), its connections listed in ``order`` (the slice's review, C2-1). PR's inlet column
    hangs from L1 alone, and L2, the pipe on its held outlet, is the bridge of the part beyond;
    PR's coupling (``m21``) puts L2's flow in the inlet's continuity, so the inlet part's flow
    change needs L2's first, whichever part the listing makes the search reach first."""
    conns = [
        connection("L1", ("R1", "port_1"), ("PR", "inlet"), pipes=pipe_list()),
        connection("L2", ("PR", "outlet"), ("V2", "inlet"), pipes=pipe_list()),
        connection("L3", ("V2", "outlet"), ("AF1", "port_1"), pipes=pipe_list()),
    ]
    data = project_dict(
        [
            reservoir("R1", level=100.0),
            _control("PR", "prv", status="active", setpoint=1.0e5),
            valve("V2", 1.0e-6),
            assigned_flow("AF1", 0.001),
        ],
        [conns[i] for i in order],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


@pytest.mark.parametrize("order", [(0, 1, 2), (1, 0, 2), (2, 1, 0)])
def test_a_prvs_coupled_bridge_flow_is_known_before_its_inlet_part_takes_its_own(
    order: tuple[int, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The slice's review, C2-1: every bridge step taken is the exact Newton step, so it satisfies
    its own linearised continuity, continuity + M21 dQ = 0, at every row to a few units in the
    last place, whatever order the connections are listed in (HEAD: in orders (1, 0, 2) and (2,
    1, 0) the search reaches the part beyond L2 first, the inlet part's flow change is taken with
    L2's still 0, and the PRV inlet's row is left at the whole flow change, 1.39e-3 m³/s)."""
    from opensolve_pipe.services.solver import gga

    taken: list[tuple[np.ndarray, Any, np.ndarray]] = []
    real = gga.bridge_step

    def recorded(*args: Any) -> Any:
        step = real(*args)
        if step is not None:
            continuity, m21 = args[6], args[4]
            taken.append((continuity.copy(), m21, step[1].copy()))
        return step

    monkeypatch.setattr(gga, "bridge_step", recorded)
    state = solve_project(prv_coupled(order))
    assert state.converged, state.convergence.message
    assert taken
    for continuity, m21, dq in taken:
        residual = continuity + m21 @ dq
        scale = max(float(np.max(np.abs(continuity))), float(np.max(np.abs(dq))))
        assert float(np.max(np.abs(residual))) <= 8 * np.spacing(scale), residual


def _check(cid: str, cracking: float, resistance: dict[str, Any] | None = None) -> dict[str, Any]:
    """An active check valve on 0.1 m ports, cracking at ``cracking`` Pa."""
    return {
        **_control(cid, "check", status="active", crackingPressure=cracking),
        **({"resistance": resistance} if resistance is not None else {}),
    }


LOOP_FLOW = 0.05
"""m³/s: AF's flow out of ``check_loop``."""
CHECK_K = 2.0
"""The check valve's K in ``check_loop`` (test input)."""


def check_loop(cv: float, cracking: float) -> Project:
    """The slice's review, F1: R1 (20 m) -> L0 -> V1 (a gate, Cv ``cv``) -> L1 -> the ideal tee TA;
    its run: L2 (10 m) -> CV (a check valve, K 2, cracking at ``cracking`` Pa) -> L3 (10 m) ->
    the ideal tee TB; its branch: L4 (100 m) -> TB; TB's run -> L5 -> AF (0.05 m³/s out). The
    steady state has CV open on the shorter path (``loop_split``)."""
    data = project_dict(
        [
            reservoir("R1", level=20.0),
            valve("V1", cv),
            tee("TA"),
            _check("CV", cracking, {"kind": "K", "value": CHECK_K}),
            tee("TB"),
            assigned_flow("AF", LOOP_FLOW),
        ],
        [
            connection("L0", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L1", ("V1", "outlet"), ("TA", "run_inlet"), pipes=pipe_list()),
            connection("L2", ("TA", "run_outlet"), ("CV", "inlet"), pipes=pipe_list(10.0)),
            connection("L3", ("CV", "outlet"), ("TB", "run_inlet"), pipes=pipe_list(10.0)),
            connection("L4", ("TA", "branch"), ("TB", "branch"), pipes=pipe_list(100.0)),
            connection("L5", ("TB", "run_outlet"), ("AF", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


def loop_split(cracking: float) -> float:
    """CV's flow in ``check_loop``, closed form: Q_cv + Q_4 = 0.05 m³/s, with the two paths'
    losses equal, h_L2(Q_cv) + h_c + c_cv Q_cv² + h_L3(Q_cv) = h_L4(Q_4) (the tees ideal),
    h_c = Δp_c/(ρ g), c_cv = K/(2 g A²) (D9), the pipes Darcy-Weisbach with fluids' Colebrook
    (``pipe_loss``, which checks each flow turbulent), solved by Brent's method (scipy brentq)."""
    from scipy.optimize import brentq

    area = math.pi * D * D / 4.0
    c_cv = CHECK_K / (2.0 * g * area * area)
    h_c = cracking / (RHO * g)

    def gap(q: float) -> float:
        own = pipe_loss(q, 10.0) + h_c + c_cv * q * q + pipe_loss(q, 10.0)
        return own - pipe_loss(LOOP_FLOW - q, 100.0)

    return float(brentq(gap, 4.0e-3, LOOP_FLOW - 4.0e-3, xtol=1.0e-16))


def test_the_loops_closed_form_holds_where_the_heads_resolve_the_check_valve() -> None:
    """Guard of the next test's premise (it passes before the change too): at Cv 1e-3 the heads
    beyond V1 are about 4.4e10 m and resolve CV's cracking head, and the solve converges with CV
    open at the closed form's flow, within D6 (0.5 %)."""
    state = solve_project(check_loop(1.0e-3, 1.0e3))
    assert state.converged, state.convergence.message
    assert state.valve_results["CV"].state == "open"
    expected = loop_split(1.0e3)
    assert state.valve_results["CV"].flow == pytest.approx(expected, rel=0.005)
    assert state.link_results["L4"].flow == pytest.approx(LOOP_FLOW - expected, rel=0.005)


def _bridge_item(state: SolvedState) -> str:
    items = [i for s in state.trace.methods.sections for i in s.items if "bridge step" in i]
    assert len(items) == 1, items
    return items[0]


@pytest.mark.parametrize(("cv", "cracking"), [(1.0e-6, 1.0e3), (1.0e-9, 1.0e3), (1.0e-9, 5.0e3)])
def test_a_status_decided_within_the_heads_round_off_lets_no_bridged_answer_stand(
    cv: float, cracking: float
) -> None:
    """The slice's review, F1: beyond V1 at Cv 1e-6 or 1e-9 the loop's EGLs are about −4.4e17 m,
    where one unit in the last place is 64 m and the stop test's round-off allowance about 390 m,
    and the head across CV (its cracking head 0.1 to 0.5 m and a few metres of loss) is lost in
    them: they read 0 m across it, and its rule closed it, though the closed form has it open
    carrying 0.032 m³/s. The run again with bridge steps converged so, every flow through L4
    (HEAD: converged, CV closed at no flow). A status decided within the round-off of the EGLs at
    its element's ends, here CV's, decides nothing: neither the run again's answer nor its reason
    stands, and the first run's message stands, word for word, with the counts of both runs; the
    methods item names CV and that round-off."""
    project = check_loop(cv, cracking)
    first = first_run(project)
    assert not first.converged
    state = solve_project(project)
    assert not state.converged
    assert state.convergence.message == first.message
    assert state.convergence.message.startswith(SINGULAR)
    assert "of 'V1'" in state.convergence.message
    assert state.convergence.inner_iterations > first.inner_iterations
    item = _bridge_item(state)
    assert "the status rule of check valve 'CV' decided within the round-off" in item, item
    assert "neither its answer nor its reason stands" in item
    assert not re.search(r"\b(inf|nan)\b", item, re.IGNORECASE)


def test_the_words_name_every_status_rule_decided_within_the_round_off() -> None:
    """CLAUDE.md D10: where a run again's statuses were decided within the round-off of the EGLs at
    their elements' ends (``status._note_unresolved``), its methods item names each element with
    its round-off. Every network above names one; two or more are named in a list with each
    one's round-off (``methods._unresolved_words``' plural branch, which no solve of the suites
    reached: the records review of the solver limits, R-10.5). Words only, on records made here
    (test inputs)."""
    from opensolve_pipe.services.solver.gga import UnresolvedRule
    from opensolve_pipe.services.solver.methods import _unresolved_words

    cv = UnresolvedRule("CV", "check valve", 393.0)
    pu = UnresolvedRule("PU", "pump", 0.0625)
    pr = UnresolvedRule("V2", "PRV", 1.5e17)
    assert _unresolved_words([cv]) == (
        "the status rule of check valve 'CV' decided within the round-off of the EGLs at its ends "
        "(±393 m, 4ε times the larger of them)"
    )
    assert _unresolved_words([cv, pu]) == (
        "the status rules of check valve 'CV' (±393 m) and pump 'PU' (±0.0625 m) decided within "
        "the round-off of the EGLs at their elements' ends (4ε times the larger of them)"
    )
    assert _unresolved_words([cv, pu, pr]) == (
        "the status rules of check valve 'CV' (±393 m), pump 'PU' (±0.0625 m) and PRV 'V2' "
        "(±1.5e+17 m) decided within the round-off of the EGLs at their elements' ends (4ε times "
        "the larger of them)"
    )


def forward_check_beyond(cv: float, cracking: float) -> Project:
    """The slice's review, F2: R1 (20 m) -> L0 -> V1 (Cv ``cv``) -> L3 -> CV (a check valve facing
    the flow, active, cracking at ``cracking`` Pa) -> L5 -> AF (0.01 m³/s out). A steady state
    exists, CV open carrying the flow (the same network with CV locked open converges so)."""
    data = project_dict(
        [
            reservoir("R1", level=20.0),
            valve("V1", cv),
            _check("CV", cracking),
            assigned_flow("AF", 0.01),
        ],
        [
            connection("L0", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L3", ("V1", "outlet"), ("CV", "inlet"), pipes=pipe_list()),
            connection("L5", ("CV", "outlet"), ("AF", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


def check_before_a_prv() -> Project:
    """The slice's review's fuzz seed 98, written out: R1 (20 m) -> L0 -> V1 (Cv 1e-9) -> L3 ->
    X2 (a check valve, 1e4 Pa) -> L5 -> the ideal tee T4; its run: L7 (1 m) -> PRV X6 (2e5
    Pa(g)) -> L9 -> E8 (0.02 m³/s out); its branch: L11 -> E10 (a plug); Maximum iterations
    100."""
    data = project_dict(
        [
            reservoir("R1", level=20.0),
            valve("V1", 1.0e-9),
            _check("X2", 1.0e4),
            tee("T4"),
            _control("X6", "prv", status="active", setpoint=2.0e5),
            assigned_flow("E8", 0.02),
            plug("E10"),
        ],
        [
            connection("L0", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L3", ("V1", "outlet"), ("X2", "inlet"), pipes=pipe_list()),
            connection("L5", ("X2", "outlet"), ("T4", "run_inlet"), pipes=pipe_list()),
            connection("L7", ("T4", "run_outlet"), ("X6", "inlet"), pipes=pipe_list(1.0)),
            connection("L9", ("X6", "outlet"), ("E8", "port_1"), pipes=pipe_list()),
            connection("L11", ("T4", "branch"), ("E10", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


@pytest.mark.parametrize(
    ("network", "named"),
    [
        pytest.param(lambda: forward_check_beyond(1.0e-6, 1.0e3), True, id="series-1e-6-1e3"),
        pytest.param(lambda: forward_check_beyond(1.0e-6, 1.0e4), True, id="series-1e-6-1e4"),
        pytest.param(lambda: forward_check_beyond(1.0e-9, 1.0e3), True, id="series-1e-9-1e3"),
        pytest.param(lambda: forward_check_beyond(1.0e-9, 1.0e4), True, id="series-1e-9-1e4"),
        pytest.param(check_before_a_prv, True, id="seed-98"),
        pytest.param(lambda: check_loop(5.0e-6, 1.0e3), False, id="loop-5e-6-1e3"),
    ],
)
def test_a_reason_reached_through_a_status_decided_within_round_off_does_not_stand(
    network: Any, named: bool
) -> None:
    """The slice's review, F2: the run again closed the check valve on a head difference lost in
    the round-off of its EGLs (about 1.8e16 m and more beyond V1), as in F1, and then ended on
    that closure's reason: "no reservoir … reaches assigned-flow node 'AF' … closed around it:
    check valve 'CV'" in series, "statuses oscillate between states already solved" for seed 98's
    X2 and the loop's CV at Cv 5e-6, though a steady state with them open exists; with Haswell's
    kernel the series at Cv 1e-6 and 1e4 Pa converged open instead (HEAD). Such a reason does not
    stand either: the first run's message stands, word for word, on both kernels, and the methods
    item names the rule. (The loop at Cv 5e-6: with Haswell's kernel the run again ends on an
    inner solve that failed, so the first run's message stands for that reason there.)"""
    project = network()
    first = first_run(project)
    assert not first.converged
    state = solve_project(project)
    assert not state.converged
    assert state.convergence.message == first.message
    assert not state.convergence.message.startswith("no reservoir")
    assert not state.convergence.message.startswith("statuses oscillate")
    item = _bridge_item(state)
    if named:
        assert "decided within the round-off" in item, item
    else:
        assert "decided within the round-off" in item or "did not converge either" in item, item


def huge_valve(c: float, flow: float) -> Project:
    """The slice's review, F3: R1 (10 m) -> L1 -> V1 (a gate whose coefficient is ``c``
    s²/m⁵ on 0.1 m, its Cv from fluids' K_to_Cv) -> L2 -> AF1 (``flow`` m³/s out), water."""
    far = assigned_flow("AF1", flow)
    data = project_dict(
        [reservoir("R1", level=LEVEL), valve("V1", cv_of(c)), far],
        [
            connection("L1", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L2", ("V1", "outlet"), ("AF1", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


_addresses = itertools.count(1)


def _post_solve(project: Project) -> dict[str, Any]:
    """The project posted to /api/v1/solve from a client of its own address (so the API's
    per-client limits never meet another test's): its solved state, after checking that no text
    of the response prints 'inf' or 'nan' (CLAUDE.md D10)."""
    from fastapi.testclient import TestClient

    from opensolve_pipe.main import app

    client = TestClient(app, client=(f"198.51.123.{next(_addresses)}", 50000))
    body = {"project": project.model_dump(mode="json", by_alias=True, exclude_none=True)}
    response = client.post("/api/v1/solve", json=body)
    assert response.status_code == 200, response.text[:500]
    assert not re.search(r"(?<![A-Za-z])(-?inf(inity)?|nan)(?![A-Za-z])", response.text, re.I), (
        re.findall(r".{80}(?<![A-Za-z])(?:-?inf(?:inity)?|nan)(?![A-Za-z]).{40}", response.text)
    )
    result: dict[str, Any] = response.json()["solvedState"]
    return result


def test_a_bridged_answer_whose_pressures_overflow_does_not_stand() -> None:
    """The slice's review, F3: V1 at c = 1e306 s²/m⁵ before 1 m³/s out. The run again converged
    with an EGL of −1.0e306 m beyond V1, whose pressure ρ g (H − z) is not a finite number: the
    response printed '-inf Pa' in BELOW_VAPOR_PRESSURE's words and sent null for the declared
    numbers pressure, absolutePressure and totalPressure of the nodes beyond V1 and V1's
    pressureDrop (HEAD). Such an answer does not stand: the first run's message stands, word for
    word, no text prints 'inf' or 'nan', and no pressure is null; the methods item says why."""
    project = huge_valve(1.0e306, 1.0)
    first = first_run(project)
    assert not first.converged
    state = _post_solve(project)
    assert not state["converged"]
    assert state["convergence"]["message"] == first.message
    for key, node in state["nodeResults"].items():
        for field in ("pressure", "absolutePressure", "totalPressure"):
            assert node[field] is not None, (key, field)
    items = [i for s in state["trace"]["methods"]["sections"] for i in s["items"]]
    [item] = [i for i in items if "bridge step" in i]
    assert "pressures beyond the largest floating-point number" in item, item


def test_a_bridged_answer_whose_pressures_are_finite_still_stands() -> None:
    """Guard (it passes before the change too): V1 at c = 1e300 s²/m⁵ before 100 m³/s out
    converges with an EGL of about −1e304 m beyond V1, whose pressures, down to about −9.79e307
    Pa, are finite numbers, as is their spread."""
    state = _post_solve(huge_valve(1.0e300, 100.0))
    assert state["converged"], state["convergence"]["message"]
    pressures = [node["pressure"] for node in state["nodeResults"].values()]
    assert all(p is not None and math.isfinite(p) for p in pressures)
    assert min(pressures) < -9.0e307


def fcv_far(setpoint: float) -> Project:
    """The review's fcv_far: R1 (10 m) -> L1 -> V1 (Cv 1e-6) -> L2 -> an active FCV FC (set to
    ``setpoint``) -> L3 -> AF1 (0.01 m³/s out)."""
    data = project_dict(
        [
            reservoir("R1", level=LEVEL),
            valve("V1", 1.0e-6),
            _control("FC", "fcv", status="active", setpoint=setpoint),
            assigned_flow("AF1", 0.01),
        ],
        [
            connection("L1", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe_list()),
            connection("L2", ("V1", "outlet"), ("FC", "inlet"), pipes=pipe_list()),
            connection("L3", ("FC", "outlet"), ("AF1", "port_1"), pipes=pipe_list()),
        ],
        fluid=custom_fluid(RHO, MU),
    )
    return Project.model_validate(data)


OVER_CONTROLLED = (
    "the control(s) 'FC' and assigned-flow node(s) 'AF1' fix the same flow with no reservoir or "
    "reference node fixing the pressure between them, so the control could hold it at any "
    "throttling or speed: that and the pressure are undetermined (over-controlled)"
)


def test_an_fcv_beyond_the_valve_keeps_its_own_reason_without_the_valves_blame() -> None:
    """The slice's review, W3, pins as built (proposal solver-limits.md §10, slice C): a first
    message that begins with the network's own reason and quotes a singular inner solve counts as
    ending on that step (``_ends_singular``), and the run again's reason stands where it does not
    end on an inner solve that failed (``_ends_failed``). The FCV set to AF1's flow beyond V1 is
    over-controlled: the first run gives that reason and then V1's singular step, quoted from an
    inner solve, which is not the cause; the run again gives the reason alone, the singular
    step's details going with it."""
    project = fcv_far(0.01)
    first = first_run(project)
    assert first.message.startswith(OVER_CONTROLLED + "; " + SINGULAR)
    assert "of 'V1'" in first.message
    outcome = solved_loop(project)
    assert outcome.bridge_rerun == "its_reason"
    state = solve_project(project)
    assert not state.converged
    assert state.convergence.message == OVER_CONTROLLED
    [flag] = [f for f in state.flags if f.code == "NOT_CONVERGED"]
    assert flag.details == {"componentIds": "FC"}


AGAIN = (
    "Its first run did not converge and met a singular Newton step on which a bridge step was "
    "available; run again taking bridge steps"
)
"""The methods item's words for the run again's trigger (the slice's review, W1): any singular
step on which ``gga.bridge_step`` gives a step, not only a lost weight's."""


def test_the_methods_item_says_what_triggers_the_run_again_and_why_each_answer_stands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slice's review, W1 and W4 (CLAUDE.md D10): the methods item states the trigger as built,
    a singular Newton step on which a bridge step was available, a lost weight before a dead end
    or an assigned flow being one such case (the fuzz solves that run again met theirs in runaway
    iterates), and for each outcome why its answer stands; where the deadline cut the run again
    short, that the counts are the first run's alone (HEAD: 'met such a step', a lost weight's)."""
    from opensolve_pipe.services.solver.budget import SolveDeadlineError

    def item(project: Project) -> str:
        return _bridge_item(solve_project(project))

    for text in (
        item(bridge(1.0e-6, "af")),
        item(parallel_pair(1.0e-7, 1.0e-7)),
    ):
        assert text.startswith(
            "A Newton step whose matrix SuperLU finds singular can be taken block by block where "
            "links alone join parts of the network with no fixed or held head to the rest (as "
            "where a nearly closed valve's weight 1/(dh/dQ) is lost in rounding beside far larger "
            "ones before a dead end or an assigned flow): "
        ), text
    taken = solved_loop(bridge(1.0e-6, "af")).bridge_steps
    assert taken > 0
    assert item(bridge(1.0e-6, "af")).endswith(
        f"{AGAIN} ({taken} taken), it converged, and that answer stands, the Newton and outer "
        "iterations of both runs counted."
    )
    assert item(reversed_check_beyond(1.0e-6)).endswith(
        "Its first run ended on a singular Newton step; run again taking bridge steps, its inner "
        "solves got past it, and it ended for the reason its message gives, which stands, the "
        "iterations of both runs counted."
    )
    assert item(parallel_pair(1.0e-7, 1.0e-7)).endswith(
        f"{AGAIN}, it did not converge either, and the first run's message stands, the "
        "iterations of both runs counted."
    )
    real = solver_status._outer_loop

    def out_of_time(built: Any, **kwargs: Any) -> Any:
        if kwargs["bridges"].take:
            raise SolveDeadlineError("the request's time budget of 45 s ran out")
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", out_of_time)
    project = bridge(1.0e-6, "af")
    state = solve_project(project)
    monkeypatch.undo()
    first = first_run(project)
    assert (state.convergence.inner_iterations, state.convergence.outer_iterations) == (
        first.inner_iterations,
        first.outer_iterations,
    )
    assert _bridge_item(state).endswith(
        f"{AGAIN}, the request's time budget ran out, and the first run's answer stands as it "
        "was, its iteration counts the first run's alone (the run again's are not counted)."
    )
