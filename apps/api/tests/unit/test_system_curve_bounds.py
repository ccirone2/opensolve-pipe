"""The system curve's flow limit and floor (docs/proposals/solver-limits.md §6.2, B-bounds:
B1-1…B1-4; CLAUDE.md D10: a claim must be shown).

B1-1: ``flow_limit`` is the true maximum flow on the arcs it builds (the least cut, Ford and
Fulkerson 1956; the assigned flows through a super-source and a super-sink, Gale 1957; Dinic's
blocking flows on the network with every arc unlimited both ways contracted, in exact
arithmetic), not the smaller of two cuts: where FCVs cross on parallel paths the least cut lies
inside the network. Where one of the two cuts is already least, the bound is the object it was.
B1-3: at a floor whose cut passes nothing, the floor's cut closed lets its side move the other
way, so every head at or below the point's holds (an 'upper' vertical, the mirror of 1.6.3's).
B1-2, B1-4: at a floor equal to the limit, a ray each way from one state, the limit's cut up and
the floor's down, means any head holds (openHeadBound 'both').

Each new vertical's foot is a closed form and is pinned by /solve with the pump on a steep curve
through the bound's flow (``test_system_curve_move_engine._holds``): 1 m on the side the claim
leaves out no steady state carries the flow, and 100 m into the side it claims one does (where
that head is below zero, a reservoir on the side the claim leaves put is moved by the same height,
which moves every head across the pump by it, ``_moved``); for 'both', heads on both sides hold.
Each refusal is pinned where only a segment holds; a conservative refusal is pinned where heads it
leaves out hold too (a true claim lost). The networks are the design's and its review's (scratch
layouts, copied here), every pipe the helpers' 0.1 m pipe, every tee ideal, every valve ideal (no
loss fully open), at z = 0. The heads are closed forms written out here: the Darcy–Weisbach losses
of the helpers' pipes (``test_system_curve_reasons.pipe_loss``, f from
``fluids.friction.Colebrook``) plus the reservoir levels; a pipe carrying no flow, an element open
at zero flow and an ideal tee lose nothing (D10). The other numbers are test inputs: the levels,
the setpoints, the assigned flows and the flows that are their sums.
"""

import importlib
import json
import math
import os
import subprocess
import sys
import time
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from opensolve_pipe.models.api import SolveOptions, SystemCurvePoint, SystemCurveResponse
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project, system_curve
from opensolve_pipe.services.solver.budget import Budget, SolveDeadlineError, use_budget
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.status import initial_controls, run_outer_loop
from opensolve_pipe.services.solver.system_curve import (
    MOVE_CHECKS,
    FlowLimit,
    flow_limit,
    pump_forced,
)

from .helpers import assigned_flow, connection, plug, reservoir, tee
from .test_system_curve_closed_at_limit import (
    LIMIT,
    _floor_at_the_limit,
    _open_head,
    _two_floating,
    _two_floating_head,
)
from .test_system_curve_limit_points import (
    A1,
    B2,
    FLOOR_DEMAND,
    FLOOR_FCV,
    _alone,
    _crossed,
    _floor,
    _grid,
)
from .test_system_curve_move_engine import _holds
from .test_system_curve_reasons import CHECK_RULE, DENSITY, G, pipe_loss, project, pump, valve

sc = importlib.import_module("opensolve_pipe.services.solver.system_curve")


def _bounds(net: Project) -> Any:
    return flow_limit(build_network(net, fluid_properties(net.fluid)), "PU")


def _elements(bound: Any) -> list[tuple[str, float]]:
    return [(c.component_id, capacity) for c, capacity in bound.elements]


def _moved(net: Project, reservoir_id: str, by: float) -> Project:
    """``net`` with reservoir ``reservoir_id`` moved up by ``by`` m (its elevation, so its head):
    where nothing on that reservoir's side of the pump changes its status, every head across the
    pump moves by −``by`` (a suction reservoir) or +``by`` (a discharge one) with it, so a head
    below zero in ``net`` is pinned as a positive one here."""
    data = net.model_dump(by_alias=True, mode="json")
    for comp in data["components"]:
        if comp["id"] == reservoir_id:
            comp["elevation"] += by
    return Project.model_validate(data)


def _vertical(p: Any, bound: str, foot: float) -> tuple[str, ...]:
    """A point with no head whose reason is valve_at_switch with ``bound`` at ``foot``; its ids."""
    assert (p.head, p.converged) == (None, False)
    r = p.reason
    assert r is not None, p.message
    assert (r.code, r.open_head_bound) == ("valve_at_switch", bound), p.message
    assert r.open_head == pytest.approx(foot, rel=1e-5)
    assert (r.assigned_flow_node_ids, r.limit_flow, r.passed_flow, r.starts_tried) == (
        (),
        None,
        None,
        (),
    )
    assert p.npsh_available is None
    return tuple(r.component_ids)


# --------------------------------------------------------------------------- B1-1: the least cut


def test_the_flow_limit_is_the_least_cut_where_fcvs_cross() -> None:
    """Two paths of two FCVs each, crossed setpoints (``_crossed``): path A passes at most A1's
    0.001 m³/s and path B at most B2's 0.001 m³/s, so the most any steady state carries is
    A1 + B2 = 0.002 m³/s, across the least cut {A1, B2}. 1.6.2 to 1.6.6 tried the two cuts at
    the pump's sides only and quoted A1 + B1 = 0.011 m³/s (an upper bound, not the maximum)."""
    limit = _bounds(_crossed())
    assert (limit.flow, _elements(limit), limit.assigned, limit.floor) == (
        A1 + B2,
        [("A1", A1), ("B2", B2)],
        (),
        None,
    )


def test_where_a_cut_at_the_pump_s_side_is_least_the_bound_is_as_before() -> None:
    """The control (B1 0.001, B2 0.01 m³/s): the cut the discharge reaches, {A1, B1}, is the
    least, A1 + B1 = 0.002 m³/s, and the bound is the object 1.6.2 to 1.6.6 built for it, its
    margin counting the 7 nodes on the discharge's side (a guard: where the two cuts already give
    the least, nothing changes)."""
    limit = _bounds(_crossed(b1=0.001, b2=0.01))
    assert (limit.flow, _elements(limit), limit.margin_nodes, limit.assigned, limit.floor) == (
        0.002,
        [("A1", A1), ("B1", 0.001)],
        7,
        (),
        None,
    )


def test_the_least_cut_s_point_is_its_fcv_s_switch() -> None:
    """At A1 + B2 every steady state passes A1 and B2 at their setpoints; with either open at
    its switch (which one the solve names depends on the processor's math library: OpenBLAS's
    Haswell kernels name A1 where the default ones name B2, the same head; not pinned), the head
    is H_R2 − H_R1 plus the losses of the three 10 m pipes at 0.002 m³/s and of path A's (or B's)
    three at 0.001 m³/s, the ideal tees and open valves losing nothing. Throttled, it holds any
    higher head: one limit point, 'lower', where 1.6.2 to 1.6.6 put it at 0.011 m³/s and said
    the statuses oscillate. Pinned: 1 m below the foot the pump runs at another flow, 100 m above
    it runs at A1 + B2. The grid is what the grid alone gives."""
    net = _crossed()
    q = A1 + B2
    foot = 10.0 - 2.0 + 3.0 * pipe_loss(q, 10.0) + 3.0 * pipe_loss(A1, 10.0)
    curve = system_curve(net, "PU")
    assert curve.points == _grid(net)
    [at] = curve.limit_points
    assert at.flow == q
    [name] = _vertical(at, "lower", foot)
    assert name in ("A1", "B2"), at.message
    assert at == _alone(net, q)
    assert not _holds(net, q, foot - 1.0)
    assert _holds(net, q, foot + 100.0)


def test_grid_flows_beyond_the_least_cut_say_so() -> None:
    """Every grid flow above A1 + B2 is beyond the limit, naming A1 and B2 and quoting 0.002
    m³/s, where 1.6.2 to 1.6.6 retried the ones below 0.011 m³/s from every start and said no
    steady state was found (closing A1 and B2) or quoted A1 + B1."""
    curve = system_curve(_crossed(), "PU")
    beyond = [p for p in curve.points if p.flow > A1 + B2]
    assert len(beyond) == 39
    for p in beyond:
        r = p.reason
        assert r is not None
        assert (r.code, r.component_ids, r.limit_flow, r.passed_flow) == (
            "beyond_limit",
            ("A1", "B2"),
            A1 + B2,
            A1 + B2,
        ), p.message


P_PR = 100_000.0
"""Pa: the PRV PR's setting (test input), 10.2 m of the helpers' fluid at z = 0."""


def _floor_of_zero(setpoint: float) -> Project:
    """R1 (10 m) -> TA (AF1, 0.01 m³/s out) -> TB (AF2, 0.02 m³/s out) -> PU -> TC (AF3, 0.01
    m³/s out), fed beside the pump by R2 (20 m) through the FCV F1 (``setpoint``). The least
    forced flow is AF3's demand less what F1 can pass."""
    comps = [
        reservoir("R1", level=10.0),
        tee("TA"),
        assigned_flow("AF1", 0.01),
        tee("TB"),
        assigned_flow("AF2", 0.02),
        pump(),
        tee("TC"),
        assigned_flow("AF3", 0.01),
        valve("F1", "fcv", setpoint=setpoint),
        reservoir("R2", level=20.0),
    ]
    ends = [
        (("R1", "port_1"), ("TA", "run_inlet")),
        (("TA", "branch"), ("AF1", "port_1")),
        (("TA", "run_outlet"), ("TB", "run_inlet")),
        (("TB", "branch"), ("AF2", "port_1")),
        (("TB", "run_outlet"), ("PU", "suction")),
        (("PU", "discharge"), ("TC", "run_inlet")),
        (("TC", "branch"), ("AF3", "port_1")),
        (("R2", "port_1"), ("F1", "inlet")),
        (("F1", "outlet"), ("TC", "run_outlet")),
    ]
    return project(comps, [connection(f"L{i}", a, b, length=10.0) for i, (a, b) in enumerate(ends)])


def test_no_floor_is_left_by_rounding_where_the_exact_one_is_zero() -> None:
    """F1 passes AF3's whole demand, 0.01 − 0.01 = 0 m³/s: no floor. In doubles the cut's sum
    goes by way of (0.01 + 0.02 + 0.01) − (0.01 + 0.02), 1.7e-18 m³/s above 0.01, and 1.6.2 to
    1.6.7 kept that as a floor, so that a point at zero flow was read as one at the floor. Where F1
    passes less than the demand by one unit in the last place, the exact floor is above zero and
    the floor stays, on F1."""
    total, outside = math.fsum([0.01, 0.02, 0.01]), math.fsum([0.01, 0.02])
    assert (total - outside) - 0.01 > 0.0  # the premise: the float sum is not zero
    assert _bounds(_floor_of_zero(0.01)).floor is None
    less = math.nextafter(0.01, 0.0)
    assert Fraction(0.01) - Fraction(less) > 0
    floor = _bounds(_floor_of_zero(less)).floor
    assert floor is not None
    assert floor.flow > 0.0
    assert _elements(floor) == [("F1", less)]


def _fcv_floor_behind_a_prv() -> Project:
    """The design's floor_eq_limit_fcv_prv: ``_floor(suction_fcv=0.015)`` (R1 (20 m) -> FCV VS
    (0.015 m³/s) -> PU -> T1; R0 (20 m) -> FCV V1 (0.005 m³/s) -> T1's branch) with D1 (0.02
    m³/s) behind a PRV PR (P_PR): T1 -> L4 -> PR -> LF -> D1."""
    data = _floor(suction_fcv=FLOOR_DEMAND - FLOOR_FCV).model_dump(by_alias=True, mode="json")
    data["components"].append(valve("PR", "prv", setpoint=P_PR))
    for conn in data["connections"]:
        if conn["id"] == "L4":
            conn["toComponentId"], conn["toPortId"] = "PR", "inlet"
    data["connections"].append(connection("LF", ("PR", "outlet"), ("D1", "port_1"), length=10.0))
    return Project.model_validate(data)


def test_a_floor_behind_a_valve_that_the_pump_s_side_does_not_reach_is_found() -> None:
    """D1 behind a PRV or a fill check valve: the two cuts 1.6.2 to 1.6.6 tried took the
    discharge's side as what reaches it through unlimited ways, which a PRV's outlet or a check
    valve's does not, so D1's demand was left out and no floor found. The least cut counts it:
    behind PR, the pump must pass D1's 0.02 m³/s less V1's 0.005 m³/s; in ``_two_floating``
    (D1 behind a PRV, a fill check valve CD from R17 the only other way into the discharge's
    side), D1's 0.02 m³/s, across CD."""
    floor = _bounds(_fcv_floor_behind_a_prv()).floor
    assert floor is not None
    assert (floor.flow, _elements(floor), floor.assigned) == (
        FLOOR_DEMAND - FLOOR_FCV,
        [("V1", FLOOR_FCV)],
        ("D1",),
    )
    floor = _bounds(_two_floating()).floor
    assert floor is not None
    assert (floor.flow, _elements(floor)) == (LIMIT, [("CD", 0.0)])


CHAIN = 495
"""Demands on the chain of ``_crossed_chain`` (test input): with its 10 other components, the
schema's 1,000 (``Project.components``)."""
CHAIN_DEMAND = 1.0e-4
"""m³/s: each demand of the chain (test input)."""


def _crossed_chain() -> Project:
    """``_crossed`` with T2's run outlet feeding a chain of CHAIN ideal tees, each tee's branch to
    a demand of CHAIN_DEMAND, the chain's far end fed by R2 (10 m) through a check valve CV: 1,000
    components. The least cut is A1 + B2 = 0.002 m³/s, the chain's demands fed from R2 too; the
    cut the discharge reaches passes A1 + B1 = 0.011 m³/s."""
    comps = [
        reservoir("R1", level=2.0),
        pump(),
        tee("T1"),
        valve("A1", "fcv", setpoint=A1),
        valve("A2", "fcv", setpoint=0.01),
        valve("B1", "fcv", setpoint=0.01),
        valve("B2", "fcv", setpoint=B2),
        tee("T2"),
        valve("CV", "check"),
        reservoir("R2", level=10.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("LA1", ("T1", "run_outlet"), ("A1", "inlet"), length=10.0),
        connection("LA2", ("A1", "outlet"), ("A2", "inlet"), length=10.0),
        connection("LA3", ("A2", "outlet"), ("T2", "run_inlet"), length=10.0),
        connection("LB1", ("T1", "branch"), ("B1", "inlet"), length=10.0),
        connection("LB2", ("B1", "outlet"), ("B2", "inlet"), length=10.0),
        connection("LB3", ("B2", "outlet"), ("T2", "branch"), length=10.0),
    ]
    end = ("T2", "run_outlet")
    for i in range(CHAIN):
        comps += [tee(f"C{i}"), assigned_flow(f"D{i}", CHAIN_DEMAND)]
        conns.append(connection(f"LC{i}", end, (f"C{i}", "run_inlet"), length=10.0))
        conns.append(connection(f"LD{i}", (f"C{i}", "branch"), (f"D{i}", "port_1"), length=5.0))
        end = (f"C{i}", "run_outlet")
    conns.append(connection("LV1", ("R2", "port_1"), ("CV", "inlet"), length=10.0))
    conns.append(connection("LV2", ("CV", "outlet"), end, length=10.0))
    return project(comps, conns)


MAX_FLOW_SECONDS = 0.1
"""s: the most ``flow_limit`` may take at the schema's 1,000 components with 495 assigned flows
(an engineering bound, the review of B1's cost: on 1.6.6 the two cuts took about 2.3 ms on its
chain of 497 demands, and Edmonds–Karp's shortest augmenting paths, one breadth-first search per
demand, 1.5 to 1.7 s; on ``_crossed_chain``, measured on one host with a test suite running
beside it, the two cuts 1.2 ms, Edmonds–Karp (the design's prototype) 0.67 s and this, contracted
and with blocking flows, 6.7 ms)."""


_CLEAN_TIMER = """
import json, sys, time
from tests.unit import test_system_curve_bounds as t
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.system_curve import flow_limit
net = getattr(t, sys.argv[1])()
built = build_network(net, fluid_properties(net.fluid))
pumps, rounds = json.loads(sys.argv[2]), int(sys.argv[3])
times = {pump: [] for pump in pumps}
for _ in range(rounds):
    for pump in pumps:
        start = time.thread_time()
        flow_limit(built, pump)
        times[pump].append(time.thread_time() - start)
print(json.dumps(times))
"""
"""The clean timer's program (``_clean_cpu_seconds``)."""


def _clean_cpu_seconds(network: str, pumps: list[str], rounds: int) -> dict[str, list[float]]:
    """The CPU time of ``rounds`` calls of ``flow_limit`` for each of ``pumps``, interleaved (the
    first pump, the second, …, then again), on the network this module's ``network`` builds,
    outside any request, so that each computes the bounds afresh. Timed in a fresh interpreter
    with coverage's environment removed and by the thread's CPU time (``time.thread_time``), so
    that the time is the code's (the records review of the solver limits, R-1, and its skeptic):
    under CI's ``pytest --cov`` coverage's tracer runs at every line of the pure-Python max-flow,
    and on Python 3.12, while any thread started under coverage lives (the API's solve executor,
    started by earlier tests in the same worker), the code runs instrumented even with the trace
    function off in this thread (``_pump_chain``'s bound for P{STAGES−2}: 13 ms in a fresh
    interpreter, 35 to 65 ms with the trace function off under ``pytest -n 4 --cov``, 71 ms on
    CI's runner); and a wall clock under bursty load favours the shorter of two interleaved calls
    (4 of 60 adversarial runs failed a ratio by wall time, none by CPU time)."""
    clean = {
        key: value for key, value in os.environ.items() if not key.startswith(("COV_", "COVERAGE_"))
    }
    ran = subprocess.run(
        [sys.executable, "-c", _CLEAN_TIMER, network, json.dumps(pumps), str(rounds)],
        cwd=Path(__file__).resolve().parents[2],
        env=clean,
        capture_output=True,
        text=True,
        check=True,
    )
    times: dict[str, list[float]] = json.loads(ran.stdout.strip().splitlines()[-1])
    return times


def test_the_least_cut_at_the_schema_s_size_takes_milliseconds() -> None:
    """``_crossed_chain``: the least cut A1 + B2, found in at most MAX_FLOW_SECONDS (the fastest
    of three calls in CPU time, timed in a fresh interpreter, ``_clean_cpu_seconds``). The chain's
    pipes and ideal tees join every demand in one node once the arcs unlimited both ways are
    contracted (no finite cut crosses one), their flows netted there, so its demands cost one
    path, where Edmonds–Karp on the uncontracted arcs, the design's prototype, took one per
    demand."""
    net = _crossed_chain()
    assert len(net.components) == 1000
    limit = flow_limit(build_network(net, fluid_properties(net.fluid)), "PU")
    assert (limit.flow, _elements(limit)) == (A1 + B2, [("A1", A1), ("B2", B2)])
    seconds = _clean_cpu_seconds("_crossed_chain", ["PU"], 3)["PU"]
    assert min(seconds) <= MAX_FLOW_SECONDS, seconds


STAGES = 332
"""Stages of ``_pump_chain`` (test input): 3 components each, with its 2 reservoirs 998, inside
the schema's 1,000 (``Project.components``)."""
STAGE_DEMAND = 2.0e-5
"""m³/s: each stage's demand in ``_pump_chain`` (test input)."""


def _pump_chain() -> Project:
    """The review of B-bounds' chain (BB-API-1): R1 (10 m) -> P0 -> T0 -> P1 -> T1 -> ... ->
    P{STAGES-1} -> T{STAGES-1} -> R2 (10 m), each tee's branch to a demand D{i} of STAGE_DEMAND,
    every pipe 1 m: 998 components. Each pump is one-way, so no two stages contract into one part
    (``_least_cuts``), and a pump's floor is the demands between it and the last stage, whose tee
    R2 feeds: those of stages i to STAGES − 2 for pump P{i}, which only P{i} can feed."""
    comps = [reservoir("R1", level=10.0), reservoir("R2", level=10.0)]
    conns = []
    end = ("R1", "port_1")
    for i in range(STAGES):
        comps += [pump(f"P{i}"), tee(f"T{i}"), assigned_flow(f"D{i}", STAGE_DEMAND)]
        conns.append(connection(f"LP{i}", end, (f"P{i}", "suction"), length=1.0))
        conns.append(
            connection(f"LT{i}", (f"P{i}", "discharge"), (f"T{i}", "run_inlet"), length=1.0)
        )
        conns.append(connection(f"LD{i}", (f"T{i}", "branch"), (f"D{i}", "port_1"), length=1.0))
        end = (f"T{i}", "run_outlet")
    conns.append(connection("LE", end, ("R2", "port_1"), length=1.0))
    return project(comps, conns)


CHAIN_SECONDS = 0.05
"""s: the most ``flow_limit`` may take for the pump of ``_pump_chain`` whose least cut lies
furthest from the source, P{STAGES−2} (an engineering bound, the review of B-bounds' BB-API-1:
measured on one host beside another workflow's suite, the fastest of three calls, 147 ms with the
levels counted in arcs, one phase per stage upstream of it, and 12.4 ms or less for every pump with
the levels counted in limited arcs only, two phases), in CPU time in a fresh interpreter
(``_clean_cpu_seconds``: 12 to 13 ms there on that host)."""

CHAIN_SCALING = 5.0
"""The most ``flow_limit`` may take for P{STAGES−2} of ``_pump_chain`` as a multiple of its time
for P1 on the same network, host and moment, beside CHAIN_SECONDS (the records review of the
solver limits, R-1, and its skeptic). The cost BB-API-1 found grows with the stages upstream of
the pump, one phase each, so it shows as this ratio, which the host's speed cancels: on one host,
the fastest of each pump's calls interleaved, 1.5 to 1.9 with the levels counted in limited arcs
only (two phases), 8.7 to 9.1 with only the levels counted in arcs and 15.5 to 20.5 on the tree
before BB-API-1's fix (both levels in arcs and exact fractions); so it catches that class on any
host, where CHAIN_SECONDS catches a slowdown common to every pump, which the ratio cancels."""

CHAIN_ROUNDS = 5
"""Interleaved calls of each pump in ``test_the_bounds_of_a_chain_that_does_not_contract_take_
milliseconds``, the fastest of each kept."""


def test_the_bounds_of_a_chain_that_does_not_contract_take_two_blocking_flows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_pump_chain``, pump P{STAGES−2}, its cost counted where the next test times it (the
    records review of the solver limits, R-1: a clock measures the host, and under CI's ``pytest
    --cov`` the coverage tracer's time too). Its limit has no maximum flow (the reservoirs, joined
    in one part with T{STAGES−1}, reach its suction through the pumps upstream: a way of
    unlimited arcs, ``_max_flow`` None). Its floor's maximum flow (``_least_cuts``: the source
    joined to its suction's part, the stage before it, by an unlimited arc, and the fixed
    supplies, the reservoirs' part's, by a limited one; each demand drains to the sink by a
    limited arc) takes two blocking flows: one for D{STAGES−3}, in its suction's part, at one
    limited arc from the source, and one for every demand further upstream, each two limited arcs
    from it (the supplies' arc and its own; the pumps upstream and the pipes add none), so the
    same two for any pump past the second, where counting every arc took one per stage upstream
    of it, STAGES − 2 here (BB-API-1: 147 ms against 12.4 ms or less; the Fix stage's probe of
    each counting, r1_phases.py)."""
    real = sc._max_flow
    phases: list[int | None] = []

    def counted(*args: Any) -> Any:
        found = real(*args)
        phases.append(None if found is None else found.phases)
        return found

    monkeypatch.setattr(sc, "_max_flow", counted)
    net = _pump_chain()
    limit = flow_limit(build_network(net, fluid_properties(net.fluid)), f"P{STAGES - 2}")
    assert limit.flow == math.inf
    assert limit.floor is not None
    assert phases == [None, 2]  # the limit's way unlimited; the floor's two blocking flows


def test_the_bounds_of_a_chain_that_does_not_contract_take_milliseconds() -> None:
    """``_pump_chain``, pump P{STAGES−2}: its floor is D{STAGES−2}'s flow, which only it can feed
    (R2 reaches T{STAGES−1} only, and P{STAGES−1} passes no reverse flow), across P{STAGES−1}; no
    limit (the reservoirs feed its suction through the pumps upstream). The demands of the stages
    upstream, each one stage further from the source, lie at one length counted in limited arcs
    (the supplies' arc and the demand's), so the maximum flow takes two phases where counting
    arcs took one per stage (the test above); found in at most CHAIN_SECONDS and at most
    CHAIN_SCALING times P1's bound on the same network (the fastest of CHAIN_ROUNDS calls of
    each, interleaved, in CPU time in a fresh interpreter, ``_clean_cpu_seconds``)."""
    net = _pump_chain()
    assert len(net.components) == 998
    pid = f"P{STAGES - 2}"
    limit = flow_limit(build_network(net, fluid_properties(net.fluid)), pid)
    assert limit.flow == math.inf
    assert limit.floor is not None
    assert (limit.floor.flow, _elements(limit.floor)) == (
        STAGE_DEMAND,
        [(f"P{STAGES - 1}", 0.0)],
    )
    times = _clean_cpu_seconds("_pump_chain", [pid, "P1"], CHAIN_ROUNDS)
    seconds, first = times[pid], times["P1"]
    assert min(seconds) <= CHAIN_SECONDS, seconds
    assert min(seconds) <= CHAIN_SCALING * min(first), (seconds, first)


def _expired() -> Budget:
    """A request's budget that has already run out (``budget.py``)."""
    return Budget(deadline=time.monotonic() - 1.0, seconds=1.0)


def test_a_curve_reached_after_the_budget_ran_out_computes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/solve's own system curves (``solve_project``) ask each running pump's curve in turn: once
    the request's budget has run out, a curve's points are not computed, and neither are its
    bounds, which cost two maximum flows a pump (the review of B-bounds, BB-API-1: on
    ``_pump_chain`` the bounds of the pumps reached after the deadline took 17.7 s past a 45 s
    budget, ``flow_limit`` having run before the points' guard)."""
    net = _pump_chain()
    built = build_network(net, fluid_properties(net.fluid))
    asked: list[str] = []
    compute = sc.flow_limit

    def counted(built: Any, element: Any) -> Any:
        asked.append(str(element))
        return compute(built, element)

    monkeypatch.setattr(sc, "flow_limit", counted)
    options = net.settings.solver_options
    with use_budget(_expired()), sc.flow_limits():
        for pid in sorted(built.pumps):
            points = sc.system_curve_points(
                built,
                pid,
                [0.0, 0.001, 0.002],
                tolerance=options.tolerance,
                max_iterations=options.max_iterations,
            )
            assert [(p.head, p.reason.code if p.reason else None) for p in points] == [
                (None, "not_computed")
            ] * 3
            assert all(p.message.startswith("not computed: ") for p in points)
    assert asked == []


def test_the_bounds_check_the_request_s_budget() -> None:
    """Each phase of the maximum flow checks the request's budget, so a request whose budget runs
    out while a curve's bounds are computed stops within one phase (``budget.py``: within one
    Newton iteration), and a curve's limit points, placed at its bounds, are not placed: its
    points say they were not computed (``limit_flows``)."""
    net = _pump_chain()
    built = build_network(net, fluid_properties(net.fluid))
    pid = f"P{STAGES - 2}"
    with use_budget(_expired()):
        with pytest.raises(SolveDeadlineError):
            flow_limit(built, pid)
        assert sc.limit_flows(built, pid, [0.0, 0.01], 0.0, 0.01) == []
    assert sc.limit_flows(built, pid, [0.0, 0.01], 0.0, 0.01) == [STAGE_DEMAND]


def test_a_curve_computes_each_pump_s_bounds_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inside one request (``workers.run_solve``) or one curve (``system_curve``,
    ``group_system_curve``), a pump's bounds are computed once and shared by every point, the
    grid's and each limit point's (``flow_limits``): the max flow is no longer computed 2 + k
    times. Outside both, each call computes them."""
    calls: list[str] = []
    compute = sc._bounds

    def counted(built: Any, forced: Any) -> Any:
        calls.append(forced.discharge)
        return compute(built, forced)

    monkeypatch.setattr(sc, "_bounds", counted)
    curve = system_curve(_floor(), "PU")
    assert len(curve.limit_points) == 2  # the floor's and the limit's
    assert len(calls) == 1
    group_system_curve(_floor(), ["PU"])
    assert len(calls) == 2
    net = _crossed()
    built = build_network(net, fluid_properties(net.fluid))
    assert flow_limit(built, "PU") == flow_limit(built, "PU")
    assert len(calls) == 4
    with sc.flow_limits():
        first = flow_limit(built, "PU")
        assert flow_limit(built, "PU") is first
    assert len(calls) == 5


# --------------------------------------------------------------------------- B1-3: the floor


OVERFLOW_DEMAND = 0.0125
"""m³/s: D1's flow in ``_overflow`` (test input), its floor."""


def _overflow(psv: tuple[str, float] | None = None) -> Project:
    """The design's overflow_floor: R1 (20 m) -> L1 -> PU -> L2 -> T1; T1's branch -> L3 -> D1
    (OVERFLOW_DEMAND); T1 -> L4 -> overflow check valve CV -> L5 -> R2 (80 m). The pump must pass
    at least D1's flow (CV keeps R2 from feeding T1), and nothing bounds it above. ``psv``: a
    valve PS of that kind and setting between T1 and D1 (T1 -> L3 -> PS -> L6 -> D1)."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        assigned_flow("D1", OVERFLOW_DEMAND),
        valve("CV", "check"),
        reservoir("R2", level=80.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L3", ("T1", "branch"), ("D1", "port_1"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("CV", "inlet"), length=10.0),
        connection("L5", ("CV", "outlet"), ("R2", "port_1"), length=10.0),
    ]
    if psv is not None:
        comps.append(valve("PS", psv[0], setpoint=psv[1]))
        conns[2] = connection("L3", ("T1", "branch"), ("PS", "inlet"), length=10.0)
        conns.append(connection("L6", ("PS", "outlet"), ("D1", "port_1"), length=10.0))
    return project(comps, conns)


def _overflow_foot() -> float:
    """H at the floor with CV open at zero flow (L4 and L5 carry nothing): T1 at R2's 80 m, so
    H = (80 + h_L2) − (20 − h_L1) = 60 + 2 h(D1's flow, 10 m)."""
    return 60.0 + 2.0 * pipe_loss(OVERFLOW_DEMAND, 10.0)


FLOOR_WORDS = "is undetermined: at this flow, the floor, "
"""The words a floor's vertical says (``_closed_at_limit`` at the floor)."""


def test_a_floor_whose_cut_passes_nothing_is_an_upper_vertical() -> None:
    """At D1's flow CV passes nothing, open at zero flow, and the head is the open one. Closed,
    CV lets T1 fall (it passes no reverse flow, and nothing else fixes T1), so every head at or
    below that one holds: 'upper', the mirror of 1.6.3's vertical at a limit. On 1.6.6 the point
    kept the one head, and /solve's duty, 17 m below it with CV shut, lay off the curve. Pinned:
    1 m above the foot the pump runs at another flow; 100 m below it (R1 moved down 100 m, which
    moves every head across the pump up by as much) it runs at D1's flow."""
    net = _overflow()
    limit = _bounds(net)
    assert limit.flow == float("inf")
    assert limit.floor is not None
    assert (limit.floor.flow, _elements(limit.floor)) == (OVERFLOW_DEMAND, [("CV", 0.0)])
    foot = _overflow_foot()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == OVERFLOW_DEMAND
    assert _vertical(at, "upper", foot) == ("CV",)
    assert at.message == (
        f"the head across the pump {FLOOR_WORDS}check valve 'CV' passes no flow ({CHECK_RULE}), "
        f"so it could also be closed, with any head across the pump at or below "
        f"{at.reason.open_head:.6g} m (with it open at zero flow), and no reservoir or reference "
        "node fixes the pressure between it and the pump"
    )
    assert not _holds(net, OVERFLOW_DEMAND, foot + 1.0)
    assert _holds(_moved(net, "R1", -100.0), OVERFLOW_DEMAND, foot)
    assert _holds(net, OVERFLOW_DEMAND, foot - 40.0)


SUPPLY = 0.02
"""m³/s: S1's supply in ``_supply`` (test input), its floor."""


def _supply() -> Project:
    """The design's supply_floor: R1 (20 m) -> LA -> check valve CVa -> LB -> TS; S1 supplies
    SUPPLY into TS's branch; TS -> L1 -> PU -> L2 -> R2 (80 m). CVa keeps TS from draining to R1:
    the pump must pass at least S1's flow."""
    comps = [
        reservoir("R1", level=20.0),
        valve("CVa", "check"),
        tee("TS"),
        assigned_flow("S1", -SUPPLY),
        pump(),
        reservoir("R2", level=80.0),
    ]
    conns = [
        connection("LA", ("R1", "port_1"), ("CVa", "inlet"), length=10.0),
        connection("LB", ("CVa", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LS", ("S1", "port_1"), ("TS", "branch"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_supply_floor_on_the_suction_side_is_an_upper_vertical() -> None:
    """At S1's flow CVa passes nothing, open at zero flow: TS at R1's 20 m (LA and LB carry
    nothing), so H = (80 + h_L2) − (20 − h_L1) = 60 + 2 h(0.02, 10 m). Closed, CVa lets TS rise,
    every head at or below that one holding: 'upper'. Pinned: 1 m above the foot the pump runs at
    another flow; 100 m below it (R2 moved up 100 m) it runs at S1's flow."""
    net = _supply()
    foot = 60.0 + 2.0 * pipe_loss(SUPPLY, 10.0)
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == SUPPLY
    assert _vertical(at, "upper", foot) == ("CVa",)
    assert FLOOR_WORDS in at.message
    assert not _holds(net, SUPPLY, foot + 1.0)
    assert _holds(_moved(net, "R2", 100.0), SUPPLY, foot)


@pytest.mark.parametrize(("net", "flow"), [(_overflow, OVERFLOW_DEMAND), (_supply, SUPPLY)])
def test_the_group_duty_check_agrees_on_the_floor_s_vertical(net: Any, flow: float) -> None:
    """The case's own solve runs the pump at the floor with the check valve shut, its rise below
    the vertical's foot: the group system curve passes through the duty on its vertical part,
    where on 1.6.6 the check said the station alone sets the level there."""
    group = group_system_curve(net(), ["PU"])
    assert group.duty is not None
    assert group.duty.flow == pytest.approx(flow, rel=1e-9)
    [point] = [p for p in group.system_points if p.is_duty]
    assert (point.head, point.reason, point.open_head_bound) == (None, "valve_at_switch", "upper")
    assert point.open_head is not None
    assert group.duty.head < point.open_head
    check = group.system_duty_check
    assert check is not None
    assert check.agrees, check.message
    assert check.head is None
    assert "any rise at or below" in check.message
    assert "the group system curve passes through the duty on its vertical part" in check.message


def test_a_grid_flow_exactly_at_the_floor_is_the_vertical_too() -> None:
    """A grid whose last flow is the floor: that point is the floor's vertical, as the limit
    point solved alone is."""
    net = _overflow()
    grid = _grid(net, 0.0, OVERFLOW_DEMAND, 5)
    assert grid[-1].flow == OVERFLOW_DEMAND
    assert _vertical(grid[-1], "upper", _overflow_foot()) == ("CV",)
    assert grid[-1] == _alone(net, OVERFLOW_DEMAND)


P_PS = 300_000.0
"""Pa: the PSV PS's setting in the refusal (test input), 30.6 m of the helpers' fluid at z = 0."""


def test_a_psv_bounding_the_fall_keeps_the_floor_s_head() -> None:
    """``_overflow`` with a PSV PS (P_PS) between T1 and D1. Closing CV lets T1 fall, but PS
    passes D1's flow only while its inlet stays at or above its setting (an open PSV turns active
    below it, and active it holds its inlet there): T1 falls from R2's 80 m only to about
    p_set/(ρg) + h(0.0125, L3) ≈ 31 m, so only heads down to about 49 m below the open head hold,
    a segment, which no one-sided bound says. The point keeps its one head (the review of B1's
    refusal case). Pinned: 40 m below holds, 55 m below and 1 m above do not."""
    net = _overflow(("psv", P_PS))
    foot = _overflow_foot()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == OVERFLOW_DEMAND
    assert at.reason is None, at.message
    assert at.head == pytest.approx(foot, rel=1e-5)
    # How far T1 can fall before PS's inlet reaches its setting (L3's loss and the velocity
    # head aside): between the pins that hold and those that do not.
    fall = 80.0 - P_PS / (DENSITY * G) - pipe_loss(OVERFLOW_DEMAND, 10.0)
    assert 40.0 < fall < 55.0
    assert _holds(net, OVERFLOW_DEMAND, foot - 40.0)
    assert not _holds(net, OVERFLOW_DEMAND, foot - 55.0)
    assert not _holds(net, OVERFLOW_DEMAND, foot + 1.0)


POCKET_DEMAND = 0.005
"""m³/s: D1's flow in ``_fcv_pocket`` (test input), EP's setpoint and the floor."""
SUCTION_DEMAND = 0.0025
"""m³/s: S1's flow on the suction's tee in ``_fcv_pocket`` (test input)."""
RELIEF_SET_ED = 150_000.0
"""Pa: the relief valve ED's set pressure in ``_fcv_pocket`` (test input), 15.3 m of the
helpers' fluid."""


def _fcv_pocket() -> Project:
    """The review of B-bounds' network (BB-API-2, gen_floor seed 858, its suction gate valve
    replaced by its two pipes): R1 (2 m) -> LS (20 m) -> TS; TS's branch -> LSB -> S1
    (SUCTION_DEMAND); TS -> L1 -> PU -> L2 -> T1; T1's branch -> LPa -> FCV EP (POCKET_DEMAND)
    -> LM -> M; M's branch -> LD -> D1 (POCKET_DEMAND); M -> LKMa -> PRV KM (250 kPa) -> LKMb ->
    RM (10 m); T1 -> LEa -> relief valve ED (RELIEF_SET_ED) -> LEb -> R2 (20 m). D1 is fed only
    through the pump (KM and ED pass no reverse flow): the floor is D1's flow, across ED and KM;
    nothing bounds it above."""
    relief = {
        "type": "relief_valve",
        "id": "ED",
        "name": "ED",
        "elevation": 0.0,
        "setPressure": RELIEF_SET_ED,
        "capacity": {"kind": "effective", "area": 2.0e-4},
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
    }
    comps = [
        reservoir("R1", level=2.0),
        pump(),
        reservoir("R2", level=20.0),
        tee("TS"),
        tee("T1"),
        assigned_flow("S1", SUCTION_DEMAND),
        valve("EP", "fcv", setpoint=POCKET_DEMAND),
        tee("M"),
        assigned_flow("D1", POCKET_DEMAND),
        valve("KM", "prv", setpoint=250_000.0),
        reservoir("RM", level=10.0),
        relief,
    ]
    conns = [
        connection("LS", ("R1", "port_1"), ("TS", "run_inlet"), length=20.0),
        connection("LSB", ("TS", "branch"), ("S1", "port_1"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("LPa", ("T1", "branch"), ("EP", "inlet"), length=10.0),
        connection("LM", ("EP", "outlet"), ("M", "run_inlet"), length=10.0),
        connection("LD", ("M", "branch"), ("D1", "port_1"), length=10.0),
        connection("LKMa", ("M", "run_outlet"), ("KM", "inlet"), length=10.0),
        connection("LKMb", ("KM", "outlet"), ("RM", "port_1"), length=10.0),
        connection("LEa", ("T1", "run_outlet"), ("ED", "inlet"), length=10.0),
        connection("LEb", ("ED", "outlet"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_an_fcv_at_its_setpoint_feeding_a_pocket_keeps_the_floor_s_head() -> None:
    """``_fcv_pocket`` at its floor: EP passes exactly its setpoint into M, open (at its switch),
    KM is open at zero flow (M at RM's 10 m) and ED closed. H = (10 + h_LM + h_LPa + h_L2) −
    (2 − h_LS − h_L1) = 8 + 4 h(D1's flow, 10 m) + h(D1's + S1's flow, 20 m). Closing the floor's
    cut (ED, KM) lets T1 fall, so heads below hold; but EP, at its switch, throttles as T1 rises,
    holding M where KM leaves it, so heads above hold too, until T1 is ED's set pressure above R2
    (about 25 m higher), a segment, which no one-sided bound says: the point keeps its one head
    (1.6.3's refusal). The mirrored test took EP, passing flow, for a join, so the rise reopened KM
    and anchored M, and an 'upper' vertical left out every head above (the review of B-bounds,
    BB-API-2). Pinned: 1 m and 20 m above hold, 26 m above does not (ED open)."""
    net = _fcv_pocket()
    limit = _bounds(net)
    assert limit.flow == math.inf
    assert limit.floor is not None
    assert limit.floor.flow == pytest.approx(POCKET_DEMAND, rel=1e-12)  # D1's, less no supply
    assert _elements(limit.floor) == [("ED", 0.0), ("KM", 0.0)]
    head = (
        8.0 + 4.0 * pipe_loss(POCKET_DEMAND, 10.0) + pipe_loss(POCKET_DEMAND + SUCTION_DEMAND, 20.0)
    )
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == limit.floor.flow
    assert at.reason is None, at.message
    assert at.head == pytest.approx(head, rel=1e-5)
    for delta in (1.0, 20.0):
        assert _holds(net, at.flow, head + delta), delta
    assert not _holds(net, at.flow, head + 26.0)


SHARED = 0.003
"""m³/s: in ``_fcv_floor_is_the_limit``, V01's setpoint and AS's supply (test input): the limit
and the floor."""
P_V00 = 250_000.0
"""Pa: the PSV V00's setting in ``_fcv_floor_is_the_limit`` (test input), 25.5 m of the helpers'
fluid at z = 0."""


def _fcv_floor_is_the_limit() -> Project:
    """The measure of B-bounds' gen 685 (the review's BB-API-2): R1 (20 m) -> P0 -> FCV SV
    (0.001 m³/s) -> P1 -> TSX; TSX's branch -> P2 -> AS (supplies SHARED); TSX -> P3 -> PU -> P4
    -> PSV V00 (P_V00) -> P5 -> FCV V01 (SHARED) -> P6 -> M01; M01's branch -> P7 -> A01 (twice
    SHARED); M01 -> L2 -> R2 (10 m). The pump passes at most V01's setpoint and at least AS's
    supply (SV passes nothing back): the floor is the limit."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        reservoir("R2", level=10.0),
        valve("SV", "fcv", setpoint=0.001),
        tee("TSX"),
        assigned_flow("AS", -SHARED),
        valve("V00", "psv", setpoint=P_V00),
        valve("V01", "fcv", setpoint=SHARED),
        tee("M01"),
        assigned_flow("A01", 2.0 * SHARED),
    ]
    conns = [
        connection("P0", ("R1", "port_1"), ("SV", "inlet"), length=10.0),
        connection("P1", ("SV", "outlet"), ("TSX", "run_inlet"), length=10.0),
        connection("P2", ("TSX", "branch"), ("AS", "port_1"), length=10.0),
        connection("P3", ("TSX", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("P4", ("PU", "discharge"), ("V00", "inlet"), length=10.0),
        connection("P5", ("V00", "outlet"), ("V01", "inlet"), length=10.0),
        connection("P6", ("V01", "outlet"), ("M01", "run_inlet"), length=10.0),
        connection("P7", ("M01", "branch"), ("A01", "port_1"), length=10.0),
        connection("L2", ("M01", "run_outlet"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_an_fcv_at_its_setpoint_where_the_floor_is_the_limit_keeps_the_head() -> None:
    """``_fcv_floor_is_the_limit`` at its floor, equal to the limit: V01 passes exactly its
    setpoint, open (at its switch), V00 holds its inlet at its setting passing that flow, SV
    passes nothing, open (TSX at R1's 20 m). H = p_set/(ρg) + v²/(2g) + h_P4 − (20 − h_P3) =
    p_set/(ρg) + v²/(2g) + 2 h(SHARED, 10 m) − 20, v the flow's velocity in P4 (V00 holds its
    inlet's pressure, its inlet pipe's velocity head on top). The mirrored test took V01, passing
    flow, for a join, the discharge's part anchored at R2 through it, and claimed 'upper' for SV;
    but V01, at its switch, throttles as the discharge rises, so heads above hold too (the review
    of B-bounds, BB-API-2): the point keeps its one head. Heads below hold as well (the level
    probe, TSD §10.4's modes d, s, b and b2, holds at every level from −1,000 m to +1,000 m on
    both OpenBLAS kernels), so every head holds there, the 'both' the engine does not show from
    this state (a conservative refusal, ``roadmap.md`` §2). Pinned: 1 m, 10 m and 100 m above
    hold. /solve's pins below the head converge or not by processor (it does not converge where
    two FCVs at their setpoints close a floor equal to the limit, solver-limits.md §7), so none is
    pinned there."""
    net = _fcv_floor_is_the_limit()
    limit = _bounds(net)
    assert limit.floor is not None
    assert (limit.flow, _elements(limit)) == (SHARED, [("V01", SHARED)])
    assert (limit.floor.flow, _elements(limit.floor)) == (SHARED, [("SV", 0.0)])
    velocity = SHARED / (math.pi * 0.1 * 0.1 / 4.0)
    head = P_V00 / (DENSITY * G) + velocity**2 / (2.0 * G) + 2.0 * pipe_loss(SHARED, 10.0) - 20.0
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == SHARED
    assert at.reason is None, at.message
    assert at.head == pytest.approx(head, rel=1e-5)
    for delta in (1.0, 10.0, 100.0):
        assert _holds(net, SHARED, head + delta), delta


# --------------------------------------------------------------------------- B1-2, B1-4: 'both'


BOTH_WORDS = "is undetermined: at this flow, both the flow limit and its floor, "
"""The words a floor equal to the limit says where any head holds (``_both_ways``)."""


def test_where_the_floor_is_the_limit_and_both_cuts_pass_nothing_any_head_holds() -> None:
    """The skeptics' network H2 (``_floor_at_the_limit``): at 0.02 m³/s V1 (the limit's cut) and
    CVa (the floor's) pass nothing, each open at zero flow, TS and T1 at the reservoirs' 20 m, H =
    2 h(0.02, 10 m). From that one state, closing V1 lets T1 rise any distance, and closing CVa
    lets TS rise any distance: any head holds ('both'; the point and the group's duty check:
    ``test_system_curve_closed_at_limit.test_where_the_floor_is_the_limit_every_head_holds``).
    Pinned at heads 0.6 m and 1 m below the foot and 1, 10 and 100 m above it, and 100 m below it
    (R0 moved up 100 m, which moves T1, and every head across the pump, up by as much)."""
    net = _floor_at_the_limit()
    foot = _open_head()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    assert set(_vertical(at, "both", foot)) == {"CVa", "V1"}
    assert BOTH_WORDS in at.message
    assert "any head across the pump holds" in at.message
    for delta in (-1.0, -0.6, 1.0, 10.0, 100.0):
        assert _holds(net, LIMIT, foot + delta), delta
    assert _holds(_moved(net, "R0", 100.0), LIMIT, foot)


def _h2_behind_a_prv() -> Project:
    """The review's refusal for 'both': H2 with a PRV PX (250 kPa) between TS and the pump's
    suction (TS -> L1 -> PX -> L9 -> PU) and R0 at 40 m."""
    data = _floor_at_the_limit().model_dump(by_alias=True, mode="json")
    data["components"].append(valve("PX", "prv", setpoint=250_000.0))
    for conn in data["connections"]:
        if conn["id"] == "L1":
            conn["toComponentId"], conn["toPortId"] = "PX", "inlet"
    data["connections"].append(connection("L9", ("PX", "outlet"), ("PU", "suction"), length=10.0))
    for comp in data["components"]:
        if comp["id"] == "R0":
            comp["liquidLevel"] = 40.0
    return Project.model_validate(data)


def test_a_prv_bounding_the_suction_s_rise_keeps_the_head() -> None:
    """H2 with PX between TS and the suction: closing CVa lets TS rise, but PX turns active at
    its setting and holds the suction there, so heads below hold only down to a bound (a
    segment), and no ray holds that way: the point keeps its one head. Pinned: 1 m to 6 m below
    hold, 7 m below and 10 m below do not; 10 m above holds."""
    net = _h2_behind_a_prv()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    assert at.reason is None, at.message
    assert at.head is not None
    for delta in (-1.0, -6.0, 10.0):
        assert _holds(net, LIMIT, at.head + delta), delta
    for delta in (-7.0, -10.0):
        assert not _holds(net, LIMIT, at.head + delta), delta


def test_the_fcvs_of_both_cuts_held_open_together_hold_any_head() -> None:
    """``_floor(suction_fcv=0.015)``: VS (the limit's cut) and V1 (the floor's) both pass their
    setpoints at 0.015 m³/s. Held open together (each at most its setpoint: AC-1 for every FCV
    held), VS throttled lowers the suction (any higher head) and V1 throttled lowers T1 (any lower
    one), from one state: 'both', at H = (20 − 2 h(0.005) + h(0.015)) − (20 − 2 h(0.015)) =
    3 h(0.015, 10 m) − 2 h(0.005, 10 m). 1.6.2 to 1.6.6 held one FCV open at a time and said the
    statuses do not converge. /solve with the rules' own statuses does not converge there
    (solver-limits.md §7, Later), so each side is pinned with the other FCV failed open, a state
    the rules allow at its switch: VS open, heads 0.5 m and 0.9 m below hold; V1 open, heads 1,
    10 and 40 m above hold."""
    q = FLOOR_DEMAND - FLOOR_FCV
    net = _floor(suction_fcv=q)
    foot = 3.0 * pipe_loss(q, 10.0) - 2.0 * pipe_loss(FLOOR_FCV, 10.0)
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == q
    assert set(_vertical(at, "both", foot)) == {"V1", "VS"}
    assert BOTH_WORDS in at.message

    def failed_open(valve_id: str) -> Project:
        data = net.model_dump(by_alias=True, mode="json")
        for comp in data["components"]:
            if comp["id"] == valve_id:
                comp["status"] = "failed_open"
        return Project.model_validate(data)

    for delta in (-0.5, -0.9):
        assert _holds(failed_open("VS"), q, foot + delta), delta
    for delta in (1.0, 10.0, 40.0):
        assert _holds(failed_open("V1"), q, foot + delta), delta


def test_both_ways_reads_no_state_where_a_held_fcv_passes_more_than_its_setpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-1 for every FCV held open together (the review of B1-2): in ``_crossed`` at 0.011
    m³/s, with a bound whose limit and floor are A1 + B1 and A2 + B2 built by hand, holding all
    four open splits the flow between the paths, A1 and B2 passing more than their setpoints, a
    state the rules never reach: no 'both' is read from it, even where each side would show a
    ray (``_side_ray`` taken as always finding one)."""
    net = _crossed()
    built = build_network(net, fluid_properties(net.fluid))
    forced = pump_forced(built, "PU")
    controls = {c.component_id: c for c in initial_controls(built, forced.pumps(0.0)).values()}
    floor = FlowLimit(0.011, ((controls["A2"], 0.01), (controls["B2"], B2)), 7)
    bound = FlowLimit(0.011, ((controls["A1"], A1), (controls["B1"], 0.01)), 7, floor=floor)
    options = net.settings.solver_options
    state = run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows={"PU": 0.011},
    )

    def both_ways() -> Any:
        return sc._both_ways(
            built,
            forced,
            0.011,
            bound,
            state,
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            checks=sc._Checks(),
        )

    ray = ([controls["A1"]], "throttled, FCV 'A1' (passing exactly its setpoint flow)")
    monkeypatch.setattr(sc, "_side_ray", lambda *args: ray)
    assert both_ways() is None
    monkeypatch.setattr(sc, "_fcv_passes_at_most", lambda *args: True)
    found = both_ways()
    assert found is not None
    assert found.reason is not None
    assert found.reason.open_head_bound == "both"


def _held_solves(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[str, ...], float]]:
    """Records each solve the system-curve module runs with FCVs held open: the FCVs held and
    the pump's forced flow, in the order they run."""
    held: list[tuple[tuple[str, ...], float]] = []
    solve = sc.run_outer_loop

    def recorded(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("held_open"):
            held.append((tuple(kwargs["held_open"]), kwargs["forced_flows"]["PU"]))
        return solve(*args, **kwargs)

    monkeypatch.setattr(sc, "run_outer_loop", recorded)
    return held


ES_SETPOINT = 0.01
"""m³/s: the FCV ES's setpoint and D1's assigned flow in ``_gen_floor_1042`` (test inputs), so
its floor and its limit."""


def _gen_floor_1042() -> Project:
    """B-bounds' review generator's seed 1042 (``gen_floor``; the merge of B-bounds, PO-1), listed
    as it lists it: R1 (10 m) -> LSa -> FCV ES (ES_SETPOINT) -> LSb -> TS; TS's branch -> LSB ->
    plug PS; TS -> L1 -> PU -> L2 -> T1; T1's branch -> LM -> M; M's branch -> LD -> D1
    (ES_SETPOINT); M -> LPM -> plug PM; T1 -> LEa -> check valve ED -> LEb -> R2 (10 m). The pump
    passes at most ES's setpoint and at least D1's flow (ED passes nothing back): the floor is
    the limit."""
    comps = [
        reservoir("R1", level=10.0),
        pump(),
        reservoir("R2", level=10.0),
        tee("TS"),
        tee("T1"),
        valve("ES", "fcv", setpoint=ES_SETPOINT),
        plug("PS"),
        tee("M"),
        assigned_flow("D1", ES_SETPOINT),
        plug("PM"),
        valve("ED", "check"),
    ]
    conns = [
        connection("LSa", ("R1", "port_1"), ("ES", "inlet"), length=10.0),
        connection("LSb", ("ES", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LSB", ("TS", "branch"), ("PS", "port_1"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("LM", ("T1", "branch"), ("M", "run_inlet"), length=10.0),
        connection("LD", ("M", "branch"), ("D1", "port_1"), length=10.0),
        connection("LPM", ("M", "run_outlet"), ("PM", "port_1"), length=10.0),
        connection("LEa", ("T1", "run_outlet"), ("ED", "inlet"), length=10.0),
        connection("LEb", ("ED", "outlet"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def _gen_floor_1042_foot() -> float:
    """The head across the pump at ES_SETPOINT with ES passing exactly its setpoint, open (an
    ideal valve, no loss), and ED open at zero flow (T1 at R2's 10 m; the plugged branches carry
    nothing): H = (10 + h_L2) − (10 − h_LSa − h_LSb − h_L1) = 4 h(ES_SETPOINT, 10 m)."""
    return 4.0 * pipe_loss(ES_SETPOINT, 10.0)


def test_both_ways_solves_no_held_state_where_the_point_s_own_solve_shows_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_gen_floor_1042`` at its floor, equal to the limit: the point's own solve converges
    (listed so; listed otherwise, or without its plugs, it does not, and the state with ES held
    open is solved and read) with ES throttled holding any higher head and ED closed letting T1
    fall, any lower head holding: 'both', at ``_gen_floor_1042_foot``. That state is read first,
    so the network with ES held open is not solved (the merge of B-bounds, PO-1): as built it was
    solved before either state was read and never read here, and merged with slice A's search
    allowance and F4's bound on the run again it spent both on a solve its point does not use
    (the rule of the merge of B-engine, MBE-1). Pinned by /solve: 1, 10 and 100 m above hold;
    0.4 and 0.6 m below, and 100 m below (R2 moved up 100 m), hold with ES failed open, a state
    the rules allow at its switch (/solve with the rules' own statuses does not converge below
    the foot, as where two FCVs close a floor equal to the limit, solver-limits.md §7)."""
    held = _held_solves(monkeypatch)
    net = _gen_floor_1042()
    foot = _gen_floor_1042_foot()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == ES_SETPOINT
    assert set(_vertical(at, "both", foot)) == {"ED", "ES"}
    assert BOTH_WORDS in at.message
    assert held == [], "a held-open state solved where the point's own solve shows 'both'"

    data = net.model_dump(by_alias=True, mode="json")
    for comp in data["components"]:
        if comp["id"] == "ES":
            comp["status"] = "failed_open"
    es_open = Project.model_validate(data)
    for delta in (1.0, 10.0, 100.0):
        assert _holds(net, ES_SETPOINT, foot + delta), delta
    for delta in (-0.4, -0.6):
        assert _holds(es_open, ES_SETPOINT, foot + delta), delta
    assert _holds(_moved(es_open, "R2", 100.0), ES_SETPOINT, foot)


def test_both_ways_reads_a_state_that_shows_both_before_solving_a_held_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_both_ways`` given a converged state that shows a ray each way (``_gen_floor_1042`` at
    its floor with ES held open, solved here, whichever way the point's own solve goes on this
    processor) claims 'both' from it and solves no network with an FCV held open (PO-1)."""
    net = _gen_floor_1042()
    built = build_network(net, fluid_properties(net.fluid))
    forced = pump_forced(built, "PU")
    options = net.settings.solver_options
    state = run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=forced.pumps(ES_SETPOINT),
        held_open=("ES",),
    )
    assert state.converged
    held = _held_solves(monkeypatch)
    found = sc._both_ways(
        built,
        forced,
        ES_SETPOINT,
        flow_limit(built, forced),
        state,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        checks=sc._Checks(),
    )
    assert found is not None
    assert found.reason is not None
    assert (found.reason.open_head_bound, found.reason.component_ids) == ("both", ("ED", "ES"))
    assert found.reason.open_head == pytest.approx(_gen_floor_1042_foot(), rel=1e-5)
    assert held == [], "a held-open state solved where the state given shows 'both'"


def _dead_branch_beside_the_limit() -> Project:
    """B-bounds' random network 532 (its measure's ``rand_paths``): R1 (2 m) -> L1 -> PU -> LS0
    -> S0; S0's branch -> P0 -> FCV V00 (0.001 m³/s) -> P1 -> check valve V01, its outlet facing
    V00 -> P2 -> check valve V02, its outlet facing V01 -> LJ0a -> J0; S0 -> P3 -> FCV V10 (0.002
    m³/s) -> P4 -> M10; M10's branch -> P5 -> A10 (0.002 m³/s); M10 -> P6 -> FCV V11 (0.01 m³/s)
    -> LJ0b -> J0's branch; J0 -> L2 -> R2 (10 m). The pump passes at most V10's setpoint (V01
    passes nothing toward J0) and at least A10's flow (V00 and V11 pass nothing back): the floor
    is the limit, 0.002 m³/s."""
    comps = [
        reservoir("R1", level=2.0),
        pump(),
        reservoir("R2", level=10.0),
        tee("S0"),
        valve("V00", "fcv", setpoint=0.001),
        valve("V01", "check"),
        valve("V02", "check"),
        valve("V10", "fcv", setpoint=0.002),
        tee("M10"),
        assigned_flow("A10", 0.002),
        valve("V11", "fcv", setpoint=0.01),
        tee("J0"),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("LS0", ("PU", "discharge"), ("S0", "run_inlet"), length=10.0),
        connection("P0", ("S0", "branch"), ("V00", "inlet"), length=10.0),
        connection("P1", ("V00", "outlet"), ("V01", "outlet"), length=10.0),
        connection("P2", ("V01", "inlet"), ("V02", "outlet"), length=10.0),
        connection("P3", ("S0", "run_outlet"), ("V10", "inlet"), length=10.0),
        connection("P4", ("V10", "outlet"), ("M10", "run_inlet"), length=10.0),
        connection("P5", ("M10", "branch"), ("A10", "port_1"), length=10.0),
        connection("P6", ("M10", "run_outlet"), ("V11", "inlet"), length=10.0),
        connection("LJ0a", ("V02", "inlet"), ("J0", "run_inlet"), length=10.0),
        connection("LJ0b", ("V11", "outlet"), ("J0", "branch"), length=10.0),
        connection("L2", ("J0", "run_outlet"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_held_open_state_is_solved_once_at_a_point(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_dead_branch_beside_the_limit`` at 0.002 m³/s, a floor equal to the limit whose point's
    solves find no steady state: ``_both_ways`` holds V10 open, the one FCV of either cut that
    passes forward, and finds no ray each way; the point, retried at the limit, then holds each
    FCV of the limit's cut open alone (``_held_open_switch``), V10: the same network, forced flow
    and held set from the same initial state, solved once (the merge of B-bounds, PO-2). Merged
    as built it was solved twice, each copy searching and running again as a solve does, so the
    curve's search allowance and the request's bound on the run again counted it twice, where
    the held-open switch alone (slices A and C) counted it once, and the second copy read what
    the first had left of them."""
    held = _held_solves(monkeypatch)
    net = _dead_branch_beside_the_limit()
    limit = _bounds(net)
    assert limit.floor is not None
    assert (limit.flow, _elements(limit)) == (0.002, [("V01", 0.0), ("V10", 0.002)])
    assert (limit.floor.flow, _elements(limit.floor)) == (0.002, [("V00", 0.0), ("V11", 0.0)])
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == 0.002
    assert held == [(("V10",), 0.002)], "a held-open state solved more than once at a point"


def test_the_case_s_rise_is_one_of_any_on_a_two_sided_vertical() -> None:
    """``_on_vertical`` with 'both': every rise holds at that flow, so the duty's rise is one of
    them however far it lies from openHead; the check agrees with no head."""
    pg = importlib.import_module("opensolve_pipe.services.pump_groups")
    duty = pg.PumpGroupDuty(
        flow=LIMIT, head=-500.0, inlet_egl=0.0, members=[], interstage_head_loss=None
    )
    point = sc.SystemCurvePointResult(
        LIMIT,
        None,
        False,
        "the head across the pump " + BOTH_WORDS + "…",
        sc.PointReason("valve_at_switch", ("CVa", "V1"), open_head=1.2, open_head_bound="both"),
    )
    check = pg._on_vertical(duty, point, "with the station's flow forced from S to D")
    assert check is not None
    assert (check.agrees, check.head) == (True, None)
    assert "any rise holds there" in check.message


def test_the_methods_summary_says_how_the_bounds_and_their_verticals_are_found() -> None:
    """CLAUDE.md D10: the Pumps section's system-curve item says that the flow limit is the least
    cut (the true maximum flow, Dinic's blocking flows cited beside Ford and Fulkerson), that a
    floor whose cut passes nothing gives the mirrored vertical, any lower head holding, and that
    at a floor equal to the limit any head holds where both rays are shown."""
    state = solve_project(_overflow(), SolveOptions(include_system_curve=False))
    pumps = next(s for s in state.trace.methods.sections if s.title == "Pumps")
    [item] = [i for i in pumps.items if i.startswith("System curve of a pump")]
    assert (  # as built, "the least such cut (the most any …, Dinic; a cut, Ford and Fulkerson),"
        # left the parenthesis it stands in open (the integration of B-bounds)
        "(an FCV at most its setpoint, a check valve, PRV, PSV or pump nothing in reverse: the "
        "least such cut, Ford and Fulkerson, the most any steady state carries, a maximum flow "
        "found exactly by blocking flows, Dinic), since no steady state carries it"
    ) in item
    assert _unclosed(item) == []
    assert "at the floor, where every element across its cut passes no flow, any lower" in item
    assert "at a floor equal to the limit, any head where a ray is shown each way" in item
    assert (  # the point's own solve first (the review of B-bounds, BB-API-3)
        "the point's own solve read first, then one with every FCV of both cuts held open "
        "together, each only where no FCV of either cut passes more than its setpoint"
    ) in item
    assert (  # an FCV at its setpoint may throttle (the review of B-bounds, BB-API-2)
        "where heads below the one solved may hold too (above it, at the floor: an FCV passing "
        "exactly its setpoint is taken as free to throttle as the head across it rises)"
    ) in item
    assert any(r.startswith("Dinic, E. A.") for r in pumps.references)


def _unclosed(text: str) -> list[str]:
    """The parentheses of ``text`` never closed, or closed with none open, each with the words
    after it."""
    opened: list[int] = []
    wrong: list[str] = []
    for i, ch in enumerate(text):
        if ch == "(":
            opened.append(i)
        elif ch == ")":
            if opened:
                opened.pop()
            else:
                wrong.append(text[max(0, i - 60) : i + 1])
    return wrong + [text[i : i + 60] for i in opened]


def test_the_group_methods_say_how_the_station_s_bounds_and_verticals_are_found() -> None:
    """The group system curve's methods item (``pump_groups``, "Points: …") says what the pump's
    does since 1.6.7 (docs/proposals/solver-limits.md §6.2): the bound is the least cut, a maximum
    flow found exactly by blocking flows (Dinic cited); at the least flow whose cut passes nothing
    the curve is vertical from the rise solved down, the mirror; at a least flow equal to the
    bound any rise holds where a ray is shown each way. As built first it still said only "the
    rise is undetermined from the one solved up" (the integration of B-bounds)."""
    curve = group_system_curve(_overflow(), ["PU"])
    [item] = [i for i in curve.methods.items if i.startswith("Points: ")]
    assert (
        "(the least cut of FCVs at their setpoints and one-way elements against the flow, with "
        "the assigned flows: the most any steady state carries, a maximum flow found exactly by "
        "blocking flows)"
    ) in item
    assert "(Ford and Fulkerson's max-flow min-cut theorem, Gale's condition, Dinic's" in item
    assert (
        "at the least flow, where every element across its cut passes no flow, from the one "
        "solved down, the mirror (unless a higher rise may hold there too)"
    ) in item
    assert (
        "at a least flow equal to the bound, any rise, where a ray is shown each way from one state"
    ) in item
    assert _unclosed(item) == []
    assert any(r.startswith("Dinic, E. A.") for r in curve.methods.references)


def test_the_group_methods_state_the_move_engine_s_refusals_as_the_pump_s_do() -> None:
    """The group system curve's methods item says where its vertical is refused as the pump's
    System curve item does (the review of the merge of slices A and C, F3): not only where a lower
    rise may hold, but where something may bound the move (only a segment of rises may hold; a
    closed PRV or PSV with a forward head, or an open PRV or PSV that is no bridge, inside the part
    that moves, taken as one that may change) or where showing the move would take more than the
    move budget, the point's (B-engine, docs/proposals/solver-limits.md §6.1; ``MOVE_CHECKS`` is
    shared by the tests of one point: the review of F4-F1, RB-7)."""
    curve = group_system_curve(_overflow(), ["PU"])
    [item] = [i for i in curve.methods.items if i.startswith("Points: ")]
    assert (
        "unless a lower rise may hold there too (a part of the station's side bounded only by "
        "elements passing no flow that it could leave closed, or the case's own duty at that flow "
        "below it), or something may bound that move (only a segment of rises may hold; a closed "
        "PRV or PSV with a forward head, or an open PRV or PSV that is no bridge, inside the part "
        "that moves is taken as one that may change), or showing the move would take more than "
        f"{MOVE_CHECKS} moves for the point, where the point keeps the rise solved"
    ) in item
    assert _unclosed(item) == []


def test_the_published_limit_points_and_open_head_say_what_they_are_since_the_least_cut() -> None:
    """The published descriptions the web reads (the OpenAPI schema): ``limitPoints`` says that its
    bounds are the least cuts, and where the curve is vertical at the floor and at a floor equal
    to the limit, and no longer that a limit point's cut may not be the least; ``openHead`` says
    what it is at the floor's closed cut and at a 'both' point, no bound there (as built first,
    each said 1.6.6's words: the integration of B-bounds)."""
    response = SystemCurveResponse.model_json_schema()
    described = response["properties"]["limitPoints"]["description"]
    assert "where the cut is not the least" not in described
    assert "the least such cut, the most any steady state carries" in described
    assert (
        "from openHead up at the limit ('lower'; a point of points at the limit says the same), "
        "unless a lower head may hold there too, where the point keeps the head solved; at the "
        "floor from openHead down ('upper'), the mirror; at a floor equal to the limit across "
        "every head ('both'), where a ray is shown each way"
    ) in described
    open_head = SystemCurvePoint.model_json_schema()["properties"]["openHead"]["description"]
    assert (
        "(at the flow limit or its floor with every element across the cut passing no flow"
    ) in open_head
    assert "openHeadBound 'both': no bound, the head of the state that shows any head" in open_head


def test_the_published_reason_says_which_ids_a_two_sided_point_names() -> None:
    """The reason's published description (``SystemCurvePoint.reason``, the OpenAPI schema the web
    reads) says what componentIds hold at a 'both' point: the elements each side's ray names, the
    FCV at its switch or the cut's elements closed that pass no flow, not both cuts' elements (the
    review of B-bounds, BB-API-3: where the limit's cut is {ES, KS} and the floor's {ED}, a ray
    on ES's switch and one on ED closed name ('ED', 'ES'), KS left out)."""
    described = SystemCurvePoint.model_json_schema()["properties"]["reason"]["description"]
    assert (
        "openHeadBound 'both'; componentIds the elements each side's ray names, the FCV at its "
        "switch or the cut's elements closed that pass no flow, in id order;"
    ) in described
    assert "both cuts' elements named" not in described


def test_a_conservative_refusal_where_heads_on_both_sides_hold() -> None:
    """``_two_floating``: the floor equals the limit, and the point keeps its one head, the move
    down meeting the PRV PR active at its setting (``test_system_curve_closed_at_limit.
    test_a_second_element_passing_nothing_on_the_other_side_keeps_the_head``). That is a
    conservative refusal: with the rules' own statuses /solve holds the flow at heads from 1 to
    25 m too (the review of B1-4: the PRV only opens, D1 being a dead end), and above it through
    CO. Pinned: 1, 10 and 20 m and 10 m above the head hold."""
    net = _two_floating()
    head = _two_floating_head()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    assert at.reason is None, at.message
    assert at.head == pytest.approx(head, rel=1e-5)
    for pinned in (1.0, 10.0, 20.0, head + 10.0):
        assert _holds(net, LIMIT, pinned), pinned


def test_a_prv_on_the_floor_s_side_refuses_both_conservatively() -> None:
    """``_fcv_floor_behind_a_prv``: the least cut now finds its floor, V1's, equal to the limit,
    VS's, both at 0.015 m³/s. Held open together, VS throttled shows every head at or above the
    open one holding, but V1 throttled lowers T1, whose PRV PR, active at its setting, the move
    engine takes as one that may change as its inlet falls (it opens), so no ray is shown below
    and no 'both': a conservative refusal, every head holding there (the review of B1-2: PR only
    turns open, D1 being a dead end). The point keeps VS's one-sided switch, 'lower' at the open
    head 3 h(0.015, 10 m) − 2 h(0.005, 10 m), as ``31c0180`` (B-engine, which saw no floor here)
    gave it; 1.6.6 named V1, 'upper', from the same head (the integration of B-bounds measured
    both). The design's guard on such a switch at a floor equal to the limit is not built (§6.2).
    Pinned, each side with the other FCV failed open: heads 1 and 10 m above hold with V1 open (VS
    throttling), and heads 0.5 m below and, R1 moved down 20 m, 20 m below hold with VS open (V1
    throttling): heads below hold too."""
    q = FLOOR_DEMAND - FLOOR_FCV
    net = _fcv_floor_behind_a_prv()
    limit = _bounds(net)
    assert limit.floor is not None
    assert (limit.flow, _elements(limit)) == (q, [("VS", q)])
    assert (limit.floor.flow, _elements(limit.floor)) == (q, [("V1", FLOOR_FCV)])
    foot = 3.0 * pipe_loss(q, 10.0) - 2.0 * pipe_loss(FLOOR_FCV, 10.0)
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == q
    assert _vertical(at, "lower", foot) == ("VS",)

    def failed_open(project: Project, valve_id: str) -> Project:
        data = project.model_dump(by_alias=True, mode="json")
        for comp in data["components"]:
            if comp["id"] == valve_id:
                comp["status"] = "failed_open"
        return Project.model_validate(data)

    for delta in (1.0, 10.0):
        assert _holds(failed_open(net, "V1"), q, foot + delta), delta
    assert _holds(failed_open(net, "VS"), q, foot - 0.5)
    assert _holds(failed_open(_moved(net, "R1", -20.0), "VS"), q, foot)
