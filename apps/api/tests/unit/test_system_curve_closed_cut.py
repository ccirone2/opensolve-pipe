"""A cut closed from every start (docs/proposals/solver-limits.md §6.3 B-closed, B2-1; CLAUDE.md
D10: a claim must be shown).

At the flow limit (or its floor), where the cut passes nothing and the status rules close it from
every start, nothing fixes the pressure on one side of the pump, where the forced and assigned
flows meet, so no solve converges and the point said 'not converged'. The anchor probe
(``_anchored_closed_cut``) holds that side's port at fixed levels as a reservoir would hold it; a
level where the held port passes no flow is a steady state of the network, from which the move
engine shows the bound's ray and, where it shows the other way too, any head holds ('both'); else
the foot is found by halving to within D6's allowance ('lower', 'upper'). The probes of a request
share one allowance of anchored solves (``ANCHOR_SOLVES``, the review's BC-R1), never run in
/solve's own curves (BC-R2) and run after every other point of the request (BC-R3); the move
engine reads an FCV of setpoint 0 as passing nothing whatever the heads (``_link_change``,
BC-R13).

The networks are the skeptics' (E, J, J2, G2b: design-sl b2 and the B-engine review's j2perm
listings), the review's (ORD2, a station of two pumps in G2b's and E's frames, a double check
across the cut), B-bounds' review generator's seed 1025 and the corpus's fuzzaf seeds (the
generator's 'assigned_flow' profile, loaded as the corpus loads them), every pipe the helpers'
0.1 m pipe, every tee ideal, every valve ideal, at z = 0 but the corpus's. The heads are closed
forms written out here: the Darcy–Weisbach losses of the helpers' pipes
(``test_system_curve_reasons.pipe_loss``, f from ``fluids.friction.Colebrook``) plus reservoir
levels and a PSV's held head p_set/(ρg) plus the velocity head of its inlet pipe; a pipe carrying
no flow, an element open at zero flow and an ideal tee lose nothing. The corpus networks' feet
have no closed form: each claim is pinned by /solve instead (the pump on a steep curve through the
head, or, below zero head, replaced by an equipment item whose rated loss at the flow is minus the
head, CLAUDE.md D18), holding the flow to within 10⁻⁶ of it (relative: the review's BC-R11). The
other numbers are test inputs or D6's allowance.
"""

import asyncio
import copy
import dataclasses
import importlib
import random
import re
import time
from typing import Any

import pytest

from opensolve_pipe import workers
from opensolve_pipe.models.api import SolveOptions, SystemCurvePoint, SystemCurveResponse
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project, system_curve
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.budget import Budget, SolveCancelledError, use_budget
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.status import (
    QTOL,
    Status,
    rerun_bound,
    run_outer_loop,
    search_allowance,
)
from tests.differential.generator import ASSIGNED_FLOW, generate

from .helpers import (
    assigned_flow,
    beside_plugged_gate,
    connection,
    make_project,
    plug,
    reservoir,
    tee,
)
from .test_rerun_bound import Reruns, api_point, as_body, comb, post
from .test_system_curve_move_engine import _d6, _holds, _j2, _ord2, h, velocity_head
from .test_system_curve_reasons import CURVE, DENSITY, G, pump, valve

sc = importlib.import_module("opensolve_pipe.services.solver.system_curve")

Q = 0.02
"""m³/s: D1's demand, the flow limit of the skeptics' networks (test input)."""
P_VP = 250_000.0
"""Pa(g): G2b's PSV VP (test input)."""
P_V1 = 300_000.0
"""Pa(g): E's PSV V1 across the cut (test input): its inlet, R0 at 20 m, lies below its
setting head, so the rules keep it closed."""
LIBRARY = [{"id": "C1", "name": "C1", "points": [{"flow": q, "head": hd} for q, hd in CURVE]}]
CLAUSE = re.compile(r" \(no solve from the network's starts converged here: .*\)$")
"""The probe's clause, which ends its message."""


def _net(comps: list[dict[str, Any]], conns: list[dict[str, Any]]) -> Project:
    return make_project(comps, conns, pump_library=LIBRARY)


def _standby(cut: dict[str, Any], *, into_tee: bool = True, psv: bool = False) -> Project:
    """R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> [PSV VP (P_VP) -> L5 ->] D1 (Q); R0 (20 m) ->
    L0 -> ``cut`` -> L3 -> T1's branch (``into_tee`` False: T1's branch -> L3 -> ``cut`` -> L0 ->
    R0, the skeptics' J)."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        cut,
        *([valve("VP", "psv", setpoint=P_VP)] if psv else []),
        assigned_flow("D1", Q),
    ]  # in the skeptics' listing (design-sl b2's h.py), which the 8 listings shuffle
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
    ]
    if into_tee:
        conns += [
            connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
            connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        ]
    else:
        conns += [
            connection("L0", ("V1", "outlet"), ("R0", "port_1"), length=10.0),
            connection("L3", ("T1", "branch"), ("V1", "inlet"), length=10.0),
        ]
    if psv:
        conns += [
            connection("L4", ("T1", "run_outlet"), ("VP", "inlet"), length=10.0),
            connection("L5", ("VP", "outlet"), ("D1", "port_1"), length=10.0),
        ]
    else:
        conns.append(connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0))
    return _net(comps, conns)


def _e() -> Project:
    """The skeptics' E: a PSV V1 across the cut, closed by its rule (inlet below its setting)."""
    return _standby(valve("V1", "psv", setpoint=P_V1))


def _j() -> Project:
    """The skeptics' J: an FCV V1 of setpoint 0 across the cut, T1 -> V1 -> R0."""
    return _standby(valve("V1", "fcv", setpoint=0.0), into_tee=False)


def _g2b() -> Project:
    """The skeptics' G2b: a check valve V1 across the cut and a PSV VP between T1 and D1."""
    return _standby(valve("V1", "check"), psv=True)


def _foot_g2b() -> float:
    """G2b's foot in closed form: below it VP closes and D1 has no feed. At it VP's inlet sits at
    its setting head p_set/(ρg) + v²/(2g) (z = 0), the discharge h(Q, L4) + h(Q, L2) above it
    (T1 ideal, its branch dead), the suction 20 m − h(Q, L1)."""
    return P_VP / (DENSITY * G) + velocity_head(Q) + 3.0 * h(Q) - 20.0


def _witness() -> float:
    """E's, J's and J2's open head: V1 at its switch, T1 at R0's 20 m, the discharge h(Q, L2)
    above it and the suction h(Q, L1) below R1's 20 m."""
    return 2.0 * h(Q)


def _listings(net: Project) -> list[tuple[str, Project]]:
    """The B-engine review's 8 listings (j2perm): as given, reversed, and ``random.Random(s)``'s
    shuffle of the components and then the connections for s = 0 to 5."""
    data = net.model_dump(by_alias=True, mode="json")
    reversed_ = copy.deepcopy(data)
    reversed_["components"].reverse()
    reversed_["connections"].reverse()
    found = [("listed", net), ("reversed", Project.model_validate(reversed_))]
    for s in range(6):
        shuffled = copy.deepcopy(data)
        rng = random.Random(s)
        rng.shuffle(shuffled["components"])
        rng.shuffle(shuffled["connections"])
        found.append((f"perm{s}", Project.model_validate(shuffled)))
    return found


def _alone(net: Project, pump_id: str = "PU", floor: bool = False) -> Any:
    """The point at the flow limit (``floor``: its floor) solved alone, as /system-curve's limit
    points are (``system_curve_points`` with one flow)."""
    built = build_network(net, fluid_properties(net.fluid))
    limit = sc.flow_limit(built, pump_id)
    bound = limit.floor if floor else limit
    assert bound is not None
    options = net.settings.solver_options
    [point] = sc.system_curve_points(
        built,
        pump_id,
        [bound.flow],
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
    )
    return point


def _claim(point: Any, bound: str, ids: tuple[str, ...]) -> float:
    """The point's vertical: valve_at_switch with this bound and these ids; its open head."""
    r = point.reason
    assert r is not None, point.message
    assert (r.code, r.open_head_bound, r.component_ids) == ("valve_at_switch", bound, ids), (
        point.message
    )
    assert point.head is None
    assert r.open_head is not None
    return float(r.open_head)


def _corpus(seed: int) -> Project:
    """The corpus's fuzzaf_<seed> (``tests.differential.corpus.load``: through the API JSON)."""
    return Project.model_validate(
        generate(seed, ASSIGNED_FLOW).model_dump(mode="json", by_alias=True)
    )


def _carries(net: Project, pump_id: str, q: float, head: float) -> bool:
    """Whether /solve carries q (to within 10⁻⁶ q) with the pump pinned to a head across it: above
    0.2 m on a steep curve through (q, head) (2000 m per m³/s, as ``_holds``), below zero head
    replaced by an equipment item whose rated loss at q is −head at the fluid's own density
    (CLAUDE.md D18: h = c Q|Q|, falling steeply with flow), inlet at the suction, outlet at the
    discharge (the review of B-closed, BC-R11: its eqpin)."""
    data = net.model_dump(by_alias=True, mode="json")
    if head > 0.2:
        steep = [(0.0, head + 2000.0 * q), (q, head), (q + 0.5 * head / 2000.0, 0.5 * head)]
        data["pumpLibrary"] = [
            *data["pumpLibrary"],
            {"id": "PIN", "name": "PIN", "points": [{"flow": f, "head": hd} for f, hd in steep]},
        ]
        for comp in data["components"]:
            if comp["id"] == pump_id:
                comp["curveId"] = "PIN"
    else:
        assert head < 0.0, "a head from 0 to 0.2 m is not pinned here"
        built = build_network(net, fluid_properties(net.fluid))
        rho = built.fluid.density
        for i, comp in enumerate(data["components"]):
            if comp["id"] == pump_id:
                ports = {p["id"]: p for p in comp["ports"]}
                data["components"][i] = {
                    "type": "equipment",
                    "id": pump_id,
                    "name": comp.get("name", pump_id),
                    "elevation": comp.get("elevation", 0.0),
                    "ports": [
                        dict(ports["suction"], id="inlet"),
                        dict(ports["discharge"], id="outlet"),
                    ],
                    "rating": {
                        "kind": "point",
                        "pressureLoss": -head * rho * built.g,
                        "flow": q,
                        "density": rho,
                    },
                }
        for conn in data["connections"]:
            for end in ("from", "to"):
                if conn[f"{end}ComponentId"] == pump_id:
                    port = conn[f"{end}PortId"]
                    conn[f"{end}PortId"] = {"suction": "inlet", "discharge": "outlet"}[port]
    state = solve_project(Project.model_validate(data), SolveOptions(include_system_curve=False))
    if not state.converged:
        return False
    if head > 0.2:
        flow = state.pump_results[pump_id].operating_flow
    else:
        flow = state.equipment_results[pump_id].flow
    return abs(flow - q) <= 1.0e-6 * q


# --------------------------------------------------------------------------- the move engine


@pytest.mark.parametrize("status", [Status.OPEN, Status.CLOSED, Status.ACTIVE])
def test_an_fcv_of_setpoint_zero_changes_with_no_move(status: Status) -> None:
    """The review's BC-R13 (change 2 of the design): in the move engine an FCV whose setpoint is 0
    passes nothing whatever the heads at its ends (``fcv_status``: closed against a reverse head,
    and once a forward head would open it, active at once at Q >= Q_set = 0), so no move of its
    inlet's or outlet's part changes it, in any status (``_link_change`` None). B-engine read a
    closed one as opening once the head across it rose ('drag'), an open one between two parts as
    changing ('self') and an active one as opening once that head fell ('drag'), refusing J's and
    J2's rays."""
    net = _j2(reverse=False)
    built = build_network(net, fluid_properties(net.fluid))
    outer = run_outer_loop(
        built,
        tolerance=net.settings.solver_options.tolerance,
        max_iterations=net.settings.solver_options.max_iterations,
        forced_flows={"PU": Q},
    )
    control = outer.controls["V1"]
    link = built.network.links[control.link]
    for a, b in [(1, 0), (0, 1), (-1, 0), (0, -1), (1, -1), (-1, 1), (1, 1), (-1, -1)]:
        change = sc._link_change(built, outer, link, control, a, b, {link.index: status})
        assert change is None, (status, a, b, change)


def test_link_change_reads_the_flow_tolerance_only_for_an_fcv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second review of B-closed's BC2-A2 (the measurer's BC2-M1): only an FCV's rule needs
    the solve's flow tolerance (``_shut_at_zero``), a max over every flow; as built,
    ``_link_change`` computed it for every element it was asked about, 747,286 times in one
    /system-curve of the B-engine review's 1,000-component costnet against 3 before, doubling
    the request's time. G2b's check valve V1 and PSV VP over four moves: not once."""
    net = _g2b()
    built = build_network(net, fluid_properties(net.fluid))
    outer = run_outer_loop(
        built,
        tolerance=net.settings.solver_options.tolerance,
        max_iterations=net.settings.solver_options.max_iterations,
        forced_flows={"PU": Q},
    )
    calls: list[int] = []
    real = sc._flow_tolerance

    def counted(state: Any) -> float:
        calls.append(1)
        return real(state)

    monkeypatch.setattr(sc, "_flow_tolerance", counted)
    for cid in ("V1", "VP"):
        control = outer.controls[cid]
        link = built.network.links[control.link]
        for a, b in [(1, 0), (0, 1), (-1, 0), (1, 1)]:
            sc._link_change(built, outer, link, control, a, b, {})
        assert calls == [], (cid, control.kind, len(calls))


def test_an_fcv_with_a_setpoint_keeps_its_rules() -> None:
    """A guard on BC-R13's reach: an FCV whose setpoint is not 0 is read as before, closed one
    'drag' as the head across it rises."""
    net = _standby(valve("V1", "fcv", setpoint=0.005))
    built = build_network(net, fluid_properties(net.fluid))
    outer = run_outer_loop(
        built,
        tolerance=net.settings.solver_options.tolerance,
        max_iterations=net.settings.solver_options.max_iterations,
        forced_flows={"PU": Q},
    )
    control = outer.controls["V1"]
    link = built.network.links[control.link]
    assert sc._link_change(built, outer, link, control, 1, 0, {link.index: Status.CLOSED}) == "drag"


# --------------------------------------------------------------------------- 'both'


def test_a_psv_closed_below_its_setting_holds_any_head_at_the_limit() -> None:
    """E: V1, a PSV whose inlet (R0, 20 m) lies below its setting, is closed by its rule from every
    start, and nothing fixes T1's pressure, where the pump's flow meets D1's: on 98f2a83 and the
    tree before B-closed the point did not converge, in every listing. Holding the discharge, the
    probe finds a level that holds; closed, V1 frees T1 both ways (a closed PSV passes nothing
    whatever T1 does), so any head holds: 'both', ('V1',), its open head V1 at its switch, T1 at
    R0's level, 2 h(Q, 10 m), in all 8 listings, alone and as /system-curve's limit point. Pinned:
    1 m below, 1 m and 100 m above it hold."""
    for name, net in _listings(_e()):
        for point in (_alone(net), *system_curve(net, "PU").limit_points):
            head = _claim(point, "both", ("V1",))
            assert head == pytest.approx(_witness(), rel=1e-6), name
            assert "between it and the pump" in point.message, name  # one element (BC-R5)
    head = _witness()
    for pinned in (head - 1.0, head + 1.0, head + 100.0):
        assert _holds(_e(), Q, pinned), pinned


@pytest.mark.parametrize("build", [_j, _j2], ids=["J", "J2"])
def test_an_fcv_of_setpoint_zero_holds_any_head_either_way(build: Any) -> None:
    """J (T1 -> V1 -> R0) and J2 (R0 -> V1 -> T1), V1 an FCV of setpoint 0: the limit and its
    floor are Q, both cuts V1. J's point did not converge in any listing; J2's in some (B-engine's
    review: 2 of 8 on the default OpenBLAS kernels), converging with V1 open at zero flow in the
    others, where BE-J2 kept the head. Now 'both', ('V1',), its open head 2 h(Q, 10 m), in every
    listing: through the probe where no start converges, through ``_both_ways`` (V1 read as
    passing nothing in every move: BC-R13) where one does. Pinned 1 m below and 100 m above (J2's
    pins as BE-J2's test, kept)."""
    net = build() if build is _j else build(reverse=False)
    for name, listed in _listings(net):
        point = _alone(listed)
        assert _claim(point, "both", ("V1",)) == pytest.approx(_witness(), rel=1e-6), name
    head = _witness()
    assert _holds(net, Q, head - 1.0), "1 m below the head does not hold"
    assert _holds(net, Q, head + 100.0), "100 m above the head does not hold"


def test_j2_reads_the_same_in_every_listing_but_for_the_probe_s_clause() -> None:
    """The review's BC-R7: J2's 'both' comes from the probe in the listings whose point converges
    from no start and from ``_both_ways`` in the others; the words are one sentence structure, so
    its message is the same in every listing but for the probe's clause, which says how it was
    shown. V1, an FCV of setpoint 0, is open at zero flow in the converged state and active at its
    setpoint in the held one, the same state of passing nothing (worded 'open at zero flow' both
    ways); one element is 'it' (BC-R5). As prototyped, the probe said '(passing no flow)' with no
    state and 'them'."""
    messages = {name: _alone(net).message for name, net in _listings(_j2(reverse=False))}
    probed = [name for name, message in messages.items() if CLAUSE.search(message)]
    assert 0 < len(probed) < len(messages), messages  # both paths met (measured: 2 of 8)
    stripped = {CLAUSE.sub("", message) for message in messages.values()}
    head = _witness()
    assert stripped == {
        "the head across the pump is undetermined: at this flow, both the flow limit and its "
        "floor, any head across the pump holds: closed, FCV 'V1' (passing no flow, with it open "
        f"at zero flow) could hold any head across the pump at or above {head:.6g} m, and closed, "
        "FCV 'V1' (passing no flow, with it open at zero flow) any at or below it (an FCV passes "
        "neither reverse flow nor more than its setpoint), and no reservoir or reference node "
        "fixes the pressure between it and the pump"
    }
    for name in probed:
        assert messages[name].endswith(
            " (no solve from the network's starts converged here: with the pump's discharge held "
            "at a fixed level, as a reservoir would hold it, no flow enters or leaves the network "
            f"there at a head across the pump of {head:.6g} m)"
        ), name


# --------------------------------------------------------------------------- 'lower' and 'upper'


def test_a_psv_in_the_freed_part_sets_the_foot() -> None:
    """G2b: V1, a check valve, closes from every start, and VP, a PSV between T1 and D1, holds its
    inlet at its setting: below the foot VP closes and D1 has no feed, above it every head holds.
    'lower' at the foot, within D6 of its closed form (7.676 m; measured 7.675986 m on both
    OpenBLAS kernels), ('V1',) (the cut's element: VP sets the foot), in all 8 listings, alone and
    as the limit point; on the tree before it did not converge in any. Pinned: 1 m and 0.05 m below
    no steady state carries Q; 0.05 m, 10 m and 100 m above one does."""
    foot = _foot_g2b()
    for name, net in _listings(_g2b()):
        for point in (_alone(net), *system_curve(net, "PU").limit_points):
            head = _claim(point, "lower", ("V1",))
            assert abs(head - foot) <= _d6(foot), name
    for below in (1.0, 0.05):
        assert not _holds(_g2b(), Q, foot - below), below
    for above in (0.05, 10.0, 100.0):
        assert _holds(_g2b(), Q, foot + above), above


@pytest.mark.parametrize("prv_first", [True, False])
def test_ord2_alone_at_its_limit_is_a_vertical(prv_first: bool) -> None:
    """B-engine's left item: ORD2's limit point solved alone did not converge in either order
    (only the grid point at the limit showed B2-4's fix). Held, the discharge's part shows the ray
    up from V1 at its switch and fails below (D1 cut off with the pocket P): 'lower' from 2 h(Q,
    10 m) within D6, ('V1',), in either order. Pinned 1 m below (no) and 100 m above (yes)."""
    net = _ord2(prv_first)
    head = _claim(_alone(net), "lower", ("V1",))
    assert abs(head - _witness()) <= _d6(_witness())
    assert not _holds(net, Q, _witness() - 1.0)
    assert _holds(net, Q, _witness() + 100.0)


def test_a_cut_element_beside_a_pocket_is_named() -> None:
    """fuzzaf_20664 PU7: the cut's element CV5 borders a pocket (T5) beside the freed part, not
    the part, so it is named as the element with a port in a part nothing fixes. 'lower', ('CV5',)
    (the design measured the foot 0.0042272 m by bisection of the level probe; the claim lies
    above it within D6). Pinned with a relative tolerance (BC-R11: Q is 8.3·10⁻⁴ m³/s): 1 m above
    holds; 1 m below, at a negative head, does not."""
    net = _corpus(20664)
    point = _alone(net, "PU7")
    head = _claim(point, "lower", ("CV5",))
    assert _carries(net, "PU7", point.flow, head + 1.0)
    assert not _carries(net, "PU7", point.flow, head - 1.0)


def test_the_foot_is_a_bordering_fcv_s_switch() -> None:
    """fuzzaf_20463 PU1: the foot is FCV7's switch, a negative head. 'lower', ('FCV7',). Pinned by
    the equipment pin (BC-R11; Q 3.6·10⁻⁵ m³/s): at the foot and 1 m above /solve carries Q to
    within 10⁻⁶ of it, D6 below it does not."""
    net = _corpus(20463)
    point = _alone(net, "PU1")
    head = _claim(point, "lower", ("FCV7",))
    assert head < -1.0
    assert _carries(net, "PU1", point.flow, head)
    assert _carries(net, "PU1", point.flow, head + 1.0)
    assert not _carries(net, "PU1", point.flow, head - _d6(head))


def test_the_floor_mirror_gives_upper() -> None:
    """fuzzaf_20256 PU12 at its floor (2.3·10⁻⁶ m³/s): the discharge's side is held (its message:
    "with the pump's discharge held at a fixed level"; the second review of B-closed, W9: this
    said the suction's), and the mirror gives 'upper', ('CV6', 'PU8'). Pinned by the equipment
    pin (negative heads): 1 m below the foot /solve carries the floor's flow; 1 m above it does
    not."""
    net = _corpus(20256)
    point = _alone(net, "PU12", floor=True)
    head = _claim(point, "upper", ("CV6", "PU8"))
    assert _carries(net, "PU12", point.flow, head - 1.0)
    assert not _carries(net, "PU12", point.flow, head + 1.0)


# --------------------------------------------------------------------------- held solves (BC2-A1)

QS = 0.004
"""m³/s: S1's supply in the second review's network (test input)."""
R2_LEVEL, R0_LEVEL = 60.0, 5.0
"""m: the levels of R2, beyond the pump, and R0, beyond the cut (test inputs)."""


def _fcv_supply(elevation: float) -> Project:
    """The second review of B-closed's network (BC2-A1, its repro_fcvd variants c and d): S1, a
    supply of QS, -> L5 (2 m) -> PSV PS (50 kPa) -> L6 -> FCV FS set to S1's flow -> L7 (30 m) ->
    T0 -> L3 (30 m) -> PU (at ``elevation``) -> L1 -> R2; T0's branch -> L8 -> check valve CV ->
    L9 (30 m) -> R0, the cut. The limit is QS (S1), the suction's side is freed."""
    pu = pump()
    pu["elevation"] = elevation
    comps = [
        assigned_flow("S1", -QS),
        valve("FS", "fcv", setpoint=QS),
        tee("T0"),
        pu,
        reservoir("R2", level=R2_LEVEL),
        reservoir("R0", level=R0_LEVEL),
        valve("PS", "psv", setpoint=50_000.0),
        valve("CV", "check"),
    ]
    conns = [
        connection("L3", ("T0", "run_outlet"), ("PU", "suction"), length=30.0),
        connection("L1", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
        connection("L5", ("S1", "port_1"), ("PS", "inlet"), length=2.0),
        connection("L6", ("PS", "outlet"), ("FS", "inlet"), length=10.0),
        connection("L7", ("FS", "outlet"), ("T0", "run_inlet"), length=30.0),
        connection("L8", ("T0", "branch"), ("CV", "inlet"), length=10.0),
        connection("L9", ("CV", "outlet"), ("R0", "port_1"), length=30.0),
    ]
    return _net(comps, conns)


def _foot_fcv_supply() -> float:
    """The network's foot in closed form: CV closed needs T0's head at or below R0's level (L8 and
    L9 carrying nothing), the discharge h(QS, L1) above R2's and the suction h(QS, L3) below T0's,
    so every head across the pump at or above R2 − R0 + h(QS, 10 m) + h(QS, 30 m) holds (S1's
    pressure floats: PS holds its inlet and FS passes its setpoint with any forward head across
    it) and none below."""
    return R2_LEVEL - R0_LEVEL + h(QS, 10.0) + h(QS, 30.0)


@pytest.mark.parametrize("elevation", [-20.0, 0.0], ids=["c", "d"])
def test_a_supply_through_an_fcv_at_its_flow_sets_no_false_foot(elevation: float) -> None:
    """The second review of B-closed's BC2-A1 (blocking): with S1's supply passing an FCV set to
    exactly its flow into the freed suction side, the held solves of 1.6.6's loop end at some
    levels with FS closed and S1 cut off ("… fix the same flow …"), a state that FS, opening
    with any forward head across it, does not force. As built each such level 'failed', and the
    halving placed the foot on a spurious edge: 'lower' 101.78, 80.66 and 80.04 m by listing
    (SkylakeX kernels; 81.30, 120.02 and 79.64 m with Haswell's), where heads from 55.3 m to
    107 m hold (the review's pins on the tree before). Each listing's point alone is now 'lower'
    from the closed-form foot within D6, naming CV, or keeps 'not converged'; 70 m, between the
    true foot and the false ones, holds."""
    net = _fcv_supply(elevation)
    foot = _foot_fcv_supply()
    found = {}
    for name, listed in _listings(net):
        point = _alone(listed)
        r = point.reason
        assert r is not None, point.message
        found[name] = (r.code, r.open_head_bound, r.component_ids, r.open_head)
    for name, (code, bound, ids, head) in found.items():
        if code == "valve_at_switch":
            assert (bound, ids) == ("lower", ("CV",)), (name, found)
            assert head is not None, (name, found)
            assert abs(head - foot) <= _d6(foot), (name, foot, found)
        else:
            assert code == "not_converged", (name, found)
    if elevation == -20.0:
        assert _carries(net, "PU", QS, 70.0), "70 m does not hold"


def _gen_rb(seed: int) -> Project:
    """The second review of B-closed's generator gen_rb (its seeds 508 and 1193, written out as
    the generator built them): a suction supply D1 through a PSV and an FCV set to D1's flow
    (508: PS17, FC15; 1193: PS15, FC13) into the pump's suction header; the cut a PSV to R0
    (508: PS4) or a check valve to R0 (1193: CV4); 1193 adds a relief valve RV10 to a drain
    reservoir RD9. The pump on curve C3, the discharge into R2; every pipe the helpers' 0.1 m
    one. Each element's elevation and setting is the generator's (test inputs)."""
    c3 = [(0.0, 80.0), (0.01, 78.0), (0.02, 73.0), (0.03, 65.0), (0.04, 52.0)]
    library = [{"id": "C3", "name": "C3", "points": [{"flow": q, "head": hd} for q, hd in c3]}]
    pu = pump()
    pu.update(elevation=-20.0, curveId="C3")
    if seed == 508:
        comps = [
            pu,
            reservoir("R2", level=60.0),
            reservoir("R0", level=5.0),
            tee("T2", elevation=100.271),
            {**valve("PS4", "psv", setpoint=-90_000.0), "elevation": 86.983},
            tee("T7", elevation=-245.262),
            plug("PG9", elevation=-76.899),
            tee("T11", elevation=-104.679),
            plug("PG13", elevation=195.432),
            {**valve("FC15", "fcv", setpoint=0.004), "elevation": -289.238},
            {**valve("PS17", "psv", setpoint=878474.4722102301), "elevation": -84.441},
            assigned_flow("D1", -0.004, elevation=135.605),
        ]
        conns = [
            connection("L1", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
            connection("L3", ("PU", "suction"), ("T2", "run_outlet"), length=30.0),
            connection("L5", ("T2", "branch"), ("PS4", "inlet"), length=10.0),
            connection("L6", ("PS4", "outlet"), ("R0", "port_1"), length=30.0),
            connection("L8", ("T2", "run_inlet"), ("T7", "run_outlet"), length=30.0),
            connection("L10", ("T7", "branch"), ("PG9", "port_1"), length=2.0),
            connection("L12", ("T7", "run_inlet"), ("T11", "run_outlet"), length=30.0),
            connection("L14", ("T11", "branch"), ("PG13", "port_1"), length=2.0),
            connection("L16", ("T11", "run_inlet"), ("FC15", "outlet"), length=30.0),
            connection("L18", ("FC15", "inlet"), ("PS17", "outlet"), length=10.0),
            connection("L19", ("PS17", "inlet"), ("D1", "port_1"), length=2.0),
        ]
    else:
        comps = [
            pu,
            reservoir("R2", level=30.0),
            reservoir("R0", level=40.0),
            tee("T2", elevation=2.985),
            {**valve("CV4", "check"), "elevation": -4.504},
            tee("T7", elevation=2.054),
            reservoir("RD9", elevation=0.005, level=0.0),
            {
                "type": "relief_valve",
                "id": "RV10",
                "name": "RV10",
                "elevation": -4.161,
                "setPressure": 195779.96060000002,
                "capacity": {"kind": "effective", "area": 0.0002},
                "ports": [
                    {"id": "inlet", "nominalSize": 0.1},
                    {"id": "outlet", "nominalSize": 0.1},
                ],
            },
            {**valve("FC13", "fcv", setpoint=0.02), "elevation": -1.399},
            {**valve("PS15", "psv", setpoint=476959.14001372), "elevation": 1.276},
            assigned_flow("D1", -0.02, elevation=4.424),
        ]
        conns = [
            connection("L1", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
            connection("L3", ("PU", "suction"), ("T2", "run_outlet"), length=10.0),
            connection("L5", ("T2", "branch"), ("CV4", "inlet"), length=30.0),
            connection("L6", ("CV4", "outlet"), ("R0", "port_1"), length=10.0),
            connection("L8", ("T2", "run_inlet"), ("T7", "run_outlet"), length=2.0),
            connection("L11", ("T7", "branch"), ("RV10", "inlet"), length=10.0),
            connection("L12", ("RV10", "outlet"), ("RD9", "port_1"), length=30.0),
            connection("L14", ("T7", "run_inlet"), ("FC13", "outlet"), length=10.0),
            connection("L16", ("FC13", "inlet"), ("PS15", "outlet"), length=10.0),
            connection("L17", ("PS15", "inlet"), ("D1", "port_1"), length=2.0),
        ]
    return make_project(comps, conns, pump_library=library)


@pytest.mark.parametrize(("seed", "held"), [(508, 60.0), (1193, 50.0)])
def test_random_suction_supplies_through_an_fcv_claim_no_foot_above_a_held_head(
    seed: int, held: float
) -> None:
    """BC2-A1's random cases: of the second review's 5,000 gen_rb networks, 11 claimed a false
    foot, every one a supply through an FCV set to its flow; 508 'lower' 80.0596 m (PS4) and 1193
    'lower' 51.0705 m (CV4, RV10) on the SkylakeX kernels. /solve carries the limit's flow with
    the pump pinned to ``held`` (a test input below those feet), so the point is no 'lower' above
    it: it keeps 'not converged' or claims a foot at or below it."""
    net = _gen_rb(seed)
    built = build_network(net, fluid_properties(net.fluid))
    q = sc.flow_limit(built, "PU").flow
    assert _carries(net, "PU", q, held), f"{held} m does not hold"
    point = _alone(net)
    r = point.reason
    assert r is not None, point.message
    if r.code == "valve_at_switch":
        assert r.open_head_bound == "lower", point.message
        assert r.open_head is not None, point.message
        assert r.open_head <= held, (r.open_head, r.component_ids)
    else:
        assert r.code == "not_converged", point.message


def test_a_held_level_whose_loop_closed_an_fcv_beside_its_supply_does_not_fail() -> None:
    """BC2-A1's rule (``_loop_closed``): a held solve that ends without converging shows nothing
    about its level where the loop closed, between a part with assigned flow and a fixed level,
    an element that the part's flow would open (here an FCV of a setpoint the supply crosses
    forward). BC2-A1's network with the suction held at its own elevation: FS closed beside S1's
    part, so the level is unknown, where as built it failed. G2b's discharge held at its own
    elevation, below the foot: VP, a PSV whose inlet lies on the held side, closed by its rule,
    cuts off D1, so the level still fails."""
    for net, port, closed_by_loop in (
        (_g2b(), "discharge", False),
        (_fcv_supply(-20.0), "suction", True),
    ):
        built = build_network(net, fluid_properties(net.fluid))
        node = built.network.node_index[getattr(built.pumps["PU"], port)]
        flow = sc.flow_limit(built, "PU").flow
        held = sc._pin(built, node, built.network.nodes[node].elevation)
        state = run_outer_loop(
            held,
            tolerance=net.settings.solver_options.tolerance,
            max_iterations=net.settings.solver_options.max_iterations,
            forced_flows={"PU": flow},
            search=False,
        )
        assert not state.converged, port
        last = state.residual_solve
        reported = {*last.isolated_nodes, *(v for s in last.disconnected_sections for v in s)}
        assert reported, state.message
        assert sc._loop_closed(held, state, reported) is closed_by_loop, state.message


def _psv_chain_up() -> Project:
    """The review of B-closed's psv_chain3_up: G2b with three PSVs in series between T1 and D1,
    settings rising toward D1 (VP1 150 kPa, VP2 200 kPa, VP3 250 kPa; test inputs), each pipe
    10 m."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        assigned_flow("D1", Q),
        valve("V1", "check"),
        valve("VP1", "psv", setpoint=150_000.0),
        valve("VP2", "psv", setpoint=200_000.0),
        valve("VP3", "psv", setpoint=P_VP),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("LC0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("LP0", ("T1", "run_outlet"), ("VP1", "inlet"), length=10.0),
        connection("LP1", ("VP1", "outlet"), ("VP2", "inlet"), length=10.0),
        connection("LP2", ("VP2", "outlet"), ("VP3", "inlet"), length=10.0),
        connection("L4", ("VP3", "outlet"), ("D1", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def test_a_chain_of_psvs_closed_in_turn_keeps_its_foot() -> None:
    """A guard on BC2-A1's rule (it holds on the build before the fix; a first version of the fix,
    which asked every part reported to be shown cut off by the rules, refused it): below the foot
    of the review's psv_chain3_up, VP3 (the highest setting, nearest D1) closes and cuts off D1,
    and the pocket between VP2 and VP3, with no assigned flow, is reported too; no element the
    loop closed there would be opened by an assigned flow, so the level fails. 'lower' ('V1',)
    within D6 of the closed form, VP3 at its switch: its inlet at p_set/(ρg) + v²/(2g), VP1 and
    VP2 open above their settings, the discharge h(Q, 10 m) above
    each of LP2, LP1, LP0 and L2 (T1 ideal, its branch dead), the suction h(Q, L1) below R1's
    20 m: p_set/(ρg) + v²/(2g) + 5 h(Q) − 20 m, in all 8 listings."""
    foot = P_VP / (DENSITY * G) + velocity_head(Q) + 5.0 * h(Q) - 20.0
    for name, net in _listings(_psv_chain_up()):
        head = _claim(_alone(net), "lower", ("V1",))
        assert abs(head - foot) <= _d6(foot), (name, head, foot)


# --------------------------------------------------------------------------- refusals (guards)


def test_a_pocket_with_no_head_refuses_both_conservatively() -> None:
    """A guard (it passes on the tree before): fuzzaf_20412 PU1. Every head holds there (the
    design's level probes and pins: −192.7 m to +1,927 m), but the move engine cannot show the
    downward ray (a closed PSV beside a pocket with no head is dragged conservatively) and no
    level fails within the probe's span, so no claim: the point keeps 'not converged', a true
    'both' refused (roadmap §2)."""
    point = _alone(_corpus(20412), "PU1")
    assert point.reason is not None
    assert point.reason.code == "not_converged", point.message


def _gen_floor_1025() -> Project:
    """B-bounds' review generator (gen_floor) seed 1025: R1 (10 m) -> ES (FCV 0.005 m³/s) -> TS;
    TS's branch: S1 (supply 0.02 m³/s); TS -> L1 -> PU -> L2 -> T1; T1's branch -> EP (PSV
    30 kPa) -> M; M's branch -> D1 (0.02 m³/s), its run a plug PM; T1 -> ED (a check valve into
    T1) -> R2 (2 m). The floor equals the limit, 0.02 m³/s: the floor's cut ES, the limit's ED."""
    comps = [
        reservoir("R1", level=10.0),
        pump(),
        reservoir("R2", level=2.0),
        tee("TS"),
        tee("T1"),
        valve("ES", "fcv", setpoint=0.005),
        assigned_flow("S1", -0.02),
        valve("EP", "psv", setpoint=30_000.0),
        tee("M"),
        assigned_flow("D1", 0.02),
        plug("PM"),
        valve("ED", "check"),
    ]
    conns = [
        connection("LSa", ("R1", "port_1"), ("ES", "inlet"), length=10.0),
        connection("LSb", ("ES", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LSB", ("TS", "branch"), ("S1", "port_1"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("LPa", ("T1", "branch"), ("EP", "inlet"), length=10.0),
        connection("LM", ("EP", "outlet"), ("M", "run_inlet"), length=10.0),
        connection("LD", ("M", "branch"), ("D1", "port_1"), length=10.0),
        connection("LPM", ("M", "run_outlet"), ("PM", "port_1"), length=10.0),
        connection("LEa", ("T1", "run_outlet"), ("ED", "outlet"), length=10.0),
        connection("LEb", ("ED", "inlet"), ("R2", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def test_no_one_sided_claim_at_a_floor_equal_to_the_limit() -> None:
    """A guard (it passes on the tree before, and failed on the design's v5): at a floor equal to
    the limit both sides of the pump may move (the limit's cut frees one, the floor's the other),
    so a held level that fails says nothing about the head. v5 claimed 'lower' −4.8027 m here,
    where heads 0.01 m to 10 m below hold (the design's certification); the probe now claims only
    'both' there, which is not shown, and the point keeps 'not converged'."""
    net = _gen_floor_1025()
    built = build_network(net, fluid_properties(net.fluid))
    limit = sc.flow_limit(built, "PU")
    assert limit.floor is not None
    assert sc._at_limit(limit.flow, limit.floor)
    point = _alone(net)
    assert point.reason is not None
    assert point.reason.code == "not_converged", point.message


def test_a_double_check_across_the_cut_is_refused() -> None:
    """A guard (the review's BC-R12, recorded): G2b with two check valves in series across the cut.
    The pocket between them is isolated in every held solve that fails, and lies outside the freed
    part, so such a level is 'unknown' and the probe refuses: a true 'lower' lost (roadmap §2)."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        valve("V2", "check"),
        valve("V1", "check"),
        valve("VP", "psv", setpoint=P_VP),
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V2", "inlet"), length=10.0),
        connection("Lv", ("V2", "outlet"), ("V1", "inlet"), length=2.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("VP", "inlet"), length=10.0),
        connection("L5", ("VP", "outlet"), ("D1", "port_1"), length=10.0),
    ]
    point = _alone(_net(comps, conns))
    assert point.reason is not None
    assert point.reason.code == "not_converged", point.message


def test_a_duty_past_the_foot_vetoes_the_claim() -> None:
    """A steady state known at the limit's flow below G2b's foot (``known``: a pump group's duty,
    its rise and its allowance) refuses the one-sided claim, as ``_closed_at_limit`` refuses it;
    one above the foot does not."""
    net = _g2b()
    built = build_network(net, fluid_properties(net.fluid))
    options = net.settings.solver_options
    foot = _foot_g2b()

    def at(rise: float) -> Any:
        [point] = sc.system_curve_points(
            built,
            "PU",
            [Q],
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            known=(Q, rise, _d6(rise)),
        )
        return point

    _claim(at(foot + 10.0), "lower", ("V1",))
    below = at(foot - 1.0)
    assert below.reason is not None
    assert below.reason.code == "not_converged", below.message


# --------------------------------------------------------------------------- stations (BC-R9)


def _station(cut: dict[str, Any], psv: bool) -> Project:
    """The review's station networks: G2b's or E's frame with a station of two pumps PUa and PUb
    in parallel between tees TS and TD (2 m spools) in the pump's place."""
    comps = [
        reservoir("R1", level=20.0),
        tee("TS"),
        pump("PUa"),
        pump("PUb"),
        tee("TD"),
        tee("T1"),
        reservoir("R0", level=20.0),
        cut,
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("TS", "run_inlet"), length=10.0),
        connection("La", ("TS", "run_outlet"), ("PUa", "suction"), length=2.0),
        connection("Lb", ("TS", "branch"), ("PUb", "suction"), length=2.0),
        connection("Lc", ("PUa", "discharge"), ("TD", "run_inlet"), length=2.0),
        connection("Ld", ("PUb", "discharge"), ("TD", "branch"), length=2.0),
        connection("L2", ("TD", "run_outlet"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
    ]
    if psv:
        comps.append(valve("VP", "psv", setpoint=P_VP))
        conns += [
            connection("L4", ("T1", "run_outlet"), ("VP", "inlet"), length=10.0),
            connection("L5", ("VP", "outlet"), ("D1", "port_1"), length=10.0),
        ]
    else:
        conns.append(connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0))
    return _net(comps, conns)


def test_a_station_s_interior_is_no_cause_of_a_failing_level() -> None:
    """The review's BC-R9: in a station's group system curve the links inside the station are held
    closed, so its interior nodes are isolated in every held solve; as prototyped they lay outside
    the freed part, so a level below G2b's foot (D1 cut off) was 'unknown', never 'fails', and a
    station got no one-sided claim. Left out of the causes (``_interior``), the duty's point, at
    the limit, is 'lower' at G2b's foot (the station's tees ideal: the same closed form), ('V1',),
    the rise across the station worded, and the duty check agrees (on the tree before: 'not
    converged', no rise, the check disagreeing)."""
    group = group_system_curve(_station(valve("V1", "check"), psv=True), ["PUa", "PUb"])
    assert group.duty is not None
    assert group.duty.flow == pytest.approx(Q, rel=1e-9)
    [duty] = [p for p in group.system_points if p.is_duty]
    assert (duty.reason, duty.open_head_bound, duty.component_ids) == (
        "valve_at_switch",
        "lower",
        ["V1"],
    ), duty.message
    assert duty.open_head is not None
    assert abs(duty.open_head - _foot_g2b()) <= _d6(_foot_g2b())
    assert "with the station's outlet held at a fixed level" in duty.message
    assert f"at a rise across the station of {duty.open_head:.6g} m" in duty.message
    check = group.system_duty_check
    assert check is not None
    assert check.agrees, check.message


def test_a_station_beside_a_closed_psv_holds_any_rise() -> None:
    """The review's station_e: E's frame with the station: the duty's point 'both' at 2 h(Q,
    10 m) (V1 at its switch), ('V1',), the check agreeing on any rise (on the tree before: 'no
    rise (not_converged)')."""
    group = group_system_curve(
        _station(valve("V1", "psv", setpoint=P_V1), psv=False), ["PUa", "PUb"]
    )
    [duty] = [p for p in group.system_points if p.is_duty]
    assert (duty.reason, duty.open_head_bound, duty.component_ids) == (
        "valve_at_switch",
        "both",
        ["V1"],
    ), duty.message
    assert duty.open_head == pytest.approx(_witness(), rel=1e-6)
    assert group.system_duty_check is not None
    assert group.system_duty_check.agrees


# --------------------------------------------------------------------------- the words


def test_the_one_sided_words_say_the_head_across_the_pump_and_d6_in_numbers() -> None:
    """The review's BC-R4: G2b's message says no 'D6' (no other message names a decision) and
    does not call a head across the pump a level: '… within 0.5 % or 0.01 m of that head', the
    held port's level the halving ends on, below the foot's by at most D6's allowance. As
    ``_closed_at_limit``'s sentence, but 'closed, it holds' for 'so it could also be closed' (V1
    is closed by its rule at the foot). The second review of B-closed's BC2-A3 and W1: at G2b's
    failing levels no held solve converged (VP closed by its rule cuts off D1), so the clause says
    what they showed, an assigned flow that cannot be carried with the discharge held that much
    lower, where as built it said 'and some does at 7.65069 m', a head extrapolated from the
    foot's and a flow no solve showed."""
    point = _alone(_g2b())
    foot = _claim(point, "lower", ("V1",))
    match = re.fullmatch(
        r"the head across the pump is undetermined: at this flow, the flow limit, check valve "
        r"'V1' passes no flow \(a check valve passes no reverse flow\); closed, it holds any head "
        rf"across the pump at or above {re.escape(f'{foot:.6g}')} m, and no reservoir or "
        r"reference node fixes the pressure between it and the pump \(no solve from the "
        r"network's starts converged here: with the pump's discharge held at a fixed level, as a "
        r"reservoir would hold it, no flow enters or leaves the network there at a head across "
        rf"the pump of {re.escape(f'{foot:.6g}')} m, and with the pump's discharge held (\S+) m "
        r"lower, within 0\.5 % or 0\.01 m of that head, an assigned flow cannot be carried\)",
        point.message,
    )
    assert match, point.message
    gap = float(match.group(1))
    assert 0.0 < gap <= _d6(foot) * (1.0 + 1e-6)
    assert "D6" not in point.message
    assert "some does" not in point.message


def test_a_failing_level_that_converged_is_quoted_by_its_own_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BC2-A3 and W1: where the failing level the halving ends on converged, the held port
    passing flow, the clause quotes that solve's own head across the pump, not one extrapolated
    from the foot's ("the head grows with t, one for one"): fuzzaf_20664 PU7, whose failing solve
    gave +0.00410921 m where the message said 'some does at -0.00509158 m', a head no solve had.
    The held port's level is quoted as the gap the halving ends on."""
    held: list[Any] = []
    real = sc._Pinned

    class Logged:  # a class, so that the ``_Pinned | None`` annotations still evaluate
        def __new__(cls, *args: Any) -> Any:
            pinned = real(*args)
            held.append(pinned)
            return pinned

    monkeypatch.setattr(sc, "_Pinned", Logged)
    point = _alone(_corpus(20664), "PU7")
    foot = _claim(point, "lower", ("CV5",))
    match = re.search(
        r"and with the pump's discharge held (\S+) m lower, within 0\.5 % or 0\.01 m of that "
        r"head, some does, at a head across the pump of (\S+) m\)$|some does at (\S+) m",
        point.message,
    )
    assert match, point.message
    quoted = match.group(2) if match.group(2) is not None else match.group(3)
    converged = [p for p in held if p.verdict == "fails" and p.outer.converged]
    assert converged, held
    assert quoted in {f"{p.head:.6g}" for p in converged}, (quoted, [p.head for p in converged])
    hi = next(p for p in held if p.holds and p.head == foot)
    assert any(f"{abs(hi.t - p.t):.6g}" == match.group(1) for p in converged), match.group(1)


def test_a_held_state_names_each_element_where_some_are_closed_by_their_rules() -> None:
    """The second review of B-closed's W2: where a probe's cut names elements some of which the
    rules close and some not, the words name each (as ``_closed_state``'s own mixed case does);
    as built the rest were 'it' ('with it open at zero flow, and check valve …'), an 'it' that
    named none of them (gen_adv seed 1159: 'check valve 'CH15' and pump 'PU4' (passing no flow,
    with it open at zero flow, and check valve 'CH15' closed by its rule)')."""
    net = _g2b()
    built = build_network(net, fluid_properties(net.fluid))
    outer = run_outer_loop(
        built,
        tolerance=net.settings.solver_options.tolerance,
        max_iterations=net.settings.solver_options.max_iterations,
        forced_flows={"PU": Q},
    )
    v1 = dataclasses.replace(outer.controls["V1"], status=Status.CLOSED)
    vp = dataclasses.replace(outer.controls["VP"], status=Status.OPEN)
    held = dataclasses.replace(outer.controls["VP"], status=Status.ACTIVE)
    assert sc._held_state(built, outer, [v1, vp]) == (
        "with PSV 'VP' open at zero flow, and check valve 'V1' closed by its rule"
    )
    assert sc._held_state(built, outer, [v1, held]) == (
        "with PSV 'VP' at its setting, passing no flow, and check valve 'V1' closed by its rule"
    )
    assert sc._held_state(built, outer, [v1]) == "with it closed by its rule"
    assert sc._held_state(built, outer, [vp]) == "with it open at zero flow"


def test_a_both_point_of_one_element_says_it() -> None:
    """The review's BC-R5: ``_both_ways``' words said 'between them' with one element (J2 listed in
    reverse converges, V1 open at zero flow, and reads 'both' there); two keep 'them' (B-bounds'
    H2, a guard)."""
    point = _alone(_j2(reverse=True))
    assert not CLAUSE.search(point.message)  # through ``_both_ways``
    assert point.message.endswith("fixes the pressure between it and the pump"), point.message


# --------------------------------------------------------------------------- the request


def _pins(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A log of the solves of ``system_curve`` in order: 'held' for an anchored one, 'solve'
    for every other run of the outer loop."""
    log: list[str] = []
    real_pin, real_run = sc._pin, sc.run_outer_loop
    pinned: set[int] = set()

    def pin(*args: Any, **kwargs: Any) -> Any:
        built = real_pin(*args, **kwargs)
        pinned.add(id(built))
        return built

    def run(built: Any, **kwargs: Any) -> Any:
        log.append("held" if id(built) in pinned else "solve")
        return real_run(built, **kwargs)

    monkeypatch.setattr(sc, "_pin", pin)
    monkeypatch.setattr(sc, "run_outer_loop", run)
    return log


def test_probes_run_after_every_other_point_of_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's BC-R3: a probe's held solves take time from the request's budget, so they run
    after every other point of the request (``AnchorProbes``): station_g2b's group system curve
    solves its duty's point first, at the limit, and its grid of 41 flows after it; every held
    solve comes after the last of the grid's solves. As prototyped, the probe ran where its point
    was met, before the grid."""
    log = _pins(monkeypatch)
    group = group_system_curve(_station(valve("V1", "check"), psv=True), ["PUa", "PUb"])
    [duty] = [p for p in group.system_points if p.is_duty]
    assert duty.reason == "valve_at_switch", duty.message
    first = log.index("held")
    assert "solve" not in log[first:], log


def _deadline_at_the_first_held_solve(
    monkeypatch: pytest.MonkeyPatch, budget: Budget, how: str
) -> None:
    """The request's budget runs out (``how``: 'deadline') or its client goes ('cancel') as the
    first held solve starts, and not before."""
    real = sc._pin

    def expire(*args: Any, **kwargs: Any) -> Any:
        if how == "deadline":
            budget.deadline = time.monotonic() - 1.0
        else:
            budget.cancelled.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(sc, "_pin", expire)


def test_a_deadline_in_a_probe_keeps_its_point_not_converged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BC-R3: a deadline met in a probe leaves its point as solved, 'not converged', not 'not
    computed', and every other point of the request as it is without the probe (G2b's grid of 41
    flows and its limit point; the grid's heads equal those of the request with no deadline)."""
    whole = system_curve(_g2b(), "PU")
    budget = Budget(deadline=time.monotonic() + 3600.0, seconds=45.0)
    _deadline_at_the_first_held_solve(monkeypatch, budget, "deadline")
    with use_budget(budget):
        cut = system_curve(_g2b(), "PU")
    [limit] = cut.limit_points
    assert limit.reason is not None
    assert limit.reason.code == "not_converged", limit.message
    assert [(p.flow, p.head, p.message) for p in cut.points] == [
        (p.flow, p.head, p.message) for p in whole.points
    ]
    _claim(whole.limit_points[0], "lower", ("V1",))


def test_a_client_that_goes_stops_the_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client's disconnect reaches the probe's held solves: the request stops
    (SolveCancelledError, as in a solve)."""
    budget = Budget(deadline=None)
    _deadline_at_the_first_held_solve(monkeypatch, budget, "cancel")
    with use_budget(budget), pytest.raises(SolveCancelledError):
        system_curve(_g2b(), "PU")


def test_a_request_s_probes_share_one_allowance() -> None:
    """The review's BC-R1: the allowance of held solves (``ANCHOR_SOLVES``) is the request's, not
    a curve call's: two curves in one request spend one ``AnchorAllowance``, and a probe that
    finds it spent refuses, its point keeping 'not converged'."""
    with sc.anchor_allowance() as allowance:
        _claim(system_curve(_g2b(), "PU").limit_points[0], "lower", ("V1",))
        once = allowance.spent
        assert 0 < once <= sc.ANCHOR_SOLVES
        _claim(system_curve(_g2b(), "PU").limit_points[0], "lower", ("V1",))
        assert allowance.spent == 2 * once  # the same request: the same allowance
        allowance.spent = allowance.solves
        [refused] = system_curve(_g2b(), "PU").limit_points
    assert refused.reason is not None
    assert refused.reason.code == "not_converged", refused.message
    assert sc.ANCHOR_SOLVES == 64


def test_each_request_enters_its_own_anchor_allowance() -> None:
    """``workers.run_solve`` enters the allowance beside the request's budget, its bound on the
    run again and its bounds cache: inside a request its curves share one; the next request has
    its own; outside a request a curve has one of its own (``system_curve``'s decorator)."""

    def work() -> Any:
        system_curve(_g2b(), "PU")
        return sc._anchors.get()

    class Connected:
        async def is_disconnected(self) -> bool:
            return False

    async def run() -> list[Any]:
        return [(await workers.run_solve(Connected(), f"r{i}", work))[0] for i in range(2)]

    first, second = asyncio.run(run())
    assert isinstance(first, sc.AnchorAllowance)
    assert isinstance(second, sc.AnchorAllowance)
    assert second is not first
    assert first.spent == second.spent > 0
    assert sc._anchors.get() is None


def test_the_probe_s_solves_take_no_search_and_no_run_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe's held solves search for no first crossing and take no run again with bridge
    steps (``run_outer_loop(..., search=False, bridges=BridgeSteps(take=False))``), so a curve's
    search allowance (slice A) and the request's bound on the run again (F4, F4-F1) are neither
    spent, read, counted nor ended by them: inside both, the probes of G2b's curve leave
    ``spent``, ``left_out``, ``failed``, ``converged`` and ``ended`` as the curve's other points
    left them. Their role in the bound is 'finding' (``status.RerunRole``: read for a claim, never
    a later solve's start, counting for nothing; the merge of B-closed and F4-F1)."""
    calls: list[dict[str, Any]] = []
    real_pin, real_run = sc._pin, sc.run_outer_loop
    pinned: set[int] = set()

    def pin(*args: Any, **kwargs: Any) -> Any:
        built = real_pin(*args, **kwargs)
        pinned.add(id(built))
        return built

    def run(built: Any, **kwargs: Any) -> Any:
        if id(built) in pinned:
            calls.append(kwargs)
        return real_run(built, **kwargs)

    monkeypatch.setattr(sc, "_pin", pin)
    monkeypatch.setattr(sc, "run_outer_loop", run)
    net = _g2b()
    built = build_network(net, fluid_properties(net.fluid))
    options = net.settings.solver_options
    probes = sc.AnchorProbes()
    with rerun_bound() as bound, search_allowance(41) as allowance:
        points = sc.system_curve_points(
            built,
            "PU",
            [Q],
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            probes=probes,
        )
        before = (
            allowance.spent,
            allowance.left_out,
            bound.ended,
            bound.left_out,
            bound.failed,
            bound.converged,
        )
        assert points[0].reason is not None
        assert points[0].reason.code == "not_converged"  # its probe waits (``probes``)
        assert calls == []
        probes.run()
        after = (
            allowance.spent,
            allowance.left_out,
            bound.ended,
            bound.left_out,
            bound.failed,
            bound.converged,
        )
    _claim(points[0], "lower", ("V1",))  # the probe replaced the point in its list
    assert before == after
    assert calls, "no held solve"
    for kwargs in calls:
        assert kwargs["search"] is False
        assert kwargs["bridges"] is not None
        assert kwargs["bridges"].take is False
        assert kwargs["rerun"] == "finding"


def _solves(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """A record of every run of the outer loop of ``system_curve_points`` and its probes that
    follow, in order: whether it is a probe's held solve (``_pin``'s network), its keyword
    arguments, whether its loop met a singular Newton step on which a bridge step was available
    (``BridgeSteps.available``, held solves only), its ``bridge_rerun``, and the bound on the run
    again of its request or call (``status.RerunBound``: failed, converged, ended, left out) and
    the curve's search allowance (``status.SearchAllowance``: spent, left out) just before it and
    just after it."""
    log: list[dict[str, Any]] = []
    real_pin, real_run = sc._pin, sc.run_outer_loop
    pinned: set[int] = set()

    def counts() -> tuple[Any, Any]:
        bound = solver_status.current_rerun_bound()
        allowance = solver_status._allowance.get()
        return (
            None if bound is None else (bound.failed, bound.converged, bound.ended, bound.left_out),
            None if allowance is None else (allowance.spent, allowance.left_out),
        )

    def pin(*args: Any, **kwargs: Any) -> Any:
        built = real_pin(*args, **kwargs)
        pinned.add(id(built))
        return built

    def run(built: Any, **kwargs: Any) -> Any:
        before = counts()
        outer = real_run(built, **kwargs)
        bridges = kwargs.get("bridges")
        log.append(
            {
                **kwargs,
                "held": id(built) in pinned,
                "available": bridges is not None and bridges.available,
                "bridge_rerun": outer.bridge_rerun,
                "before": before,
                "after": counts(),
            }
        )
        return outer

    monkeypatch.setattr(sc, "_pin", pin)
    monkeypatch.setattr(sc, "run_outer_loop", run)
    return log


def _held_take_no_run_again(log: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The held solves of ``log`` (``_solves``), each checked: 'finding' (``status.RerunRole``),
    no search for a first crossing, no bridge step taken, no run again ('left_out' included), and
    the bound on the run again and the search allowance as it found them; they come after every
    other solve of the log (``AnchorProbes``)."""
    held = [s for s in log if s["held"]]
    assert held, "no held solve"
    first = log.index(held[0])
    assert all(s["held"] for s in log[first:])
    for s in held:
        assert s["rerun"] == "finding"
        assert s["search"] is False
        assert s["bridges"].take is False
        assert s["bridge_rerun"] is None
        assert s["before"] == s["after"]
    return held


class _Connected:
    async def is_disconnected(self) -> bool:
        return False


@pytest.mark.parametrize("failures", [1, 2])
def test_a_probe_after_failed_runs_again_in_its_request_is_the_bare_one(
    monkeypatch: pytest.MonkeyPatch, failures: int
) -> None:
    """The merge of B-closed and F4-F1: the probe's held solves are 'finding' in the bound on the
    run again (``status.RerunRole``), and take no run again (``bridges`` given), so a bound that
    earlier solves of the request have counted or ended changes no probe. One request
    (``workers.run_solve``): F4's comb of 10 gates at Cv 1e-9 solved once or twice, each run again
    failing (once: the bound still running; twice: ended, failed runs again outnumbering converged
    ones by two), then G2b's curve, whose limit point's probe claims 'lower' at G2b's foot: the
    curve is the bare call's, point for point, its limit point too; no solve of G2b's curve meets
    a bridgeable singular step, the held solves come after every other solve of the curve, and
    each leaves the request's bound as it found it."""
    bare = system_curve(_g2b(), "PU")
    reruns = Reruns(monkeypatch)
    log = _solves(monkeypatch)

    def work() -> Any:
        bound = solver_status.current_rerun_bound()
        assert bound is not None
        for _ in range(failures):
            assert not solve_project(comb(10, 1.0e-9)).converged
        counted = (bound.failed, bound.converged, bound.ended, bound.left_out)
        curve = system_curve(_g2b(), "PU")
        return counted, curve, (bound.failed, bound.converged, bound.ended, bound.left_out)

    (counted, curve, after), _ = asyncio.run(workers.run_solve(_Connected(), "probe", work))
    assert counted == (failures, 0, None if failures == 1 else "first_stands", 0)
    assert after == counted
    assert reruns.outcomes == ["first_stands"] * failures  # the comb's: none of G2b's curve
    held = _held_take_no_run_again(log)
    assert all(s["before"][0] == counted for s in held)
    assert not any(s["available"] for s in held)
    foot = _claim(curve.limit_points[0], "lower", ("V1",))
    assert abs(foot - _foot_g2b()) <= _d6(_foot_g2b())
    assert [api_point(p) for p in [*curve.points, *curve.limit_points]] == [
        api_point(p) for p in [*bare.points, *bare.limit_points]
    ]


def test_a_probing_point_first_in_a_request_leaves_its_later_runs_again_as_they_were(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge of B-closed and F4-F1: a probing point met first in a request leaves the runs
    again of the request's later points as they are without it. /pump-group-curve's group system
    curve of station_g2b beside a plugged gate (``helpers.beside_plugged_gate``): its duty's
    point, at the limit, solved first, converges from no start and waits for its probe; its later
    points meet the gate's singular step, run again and end the request's bound. Its probe's held
    solves come after every other solve, and the first meets the gate's bridgeable singular step
    and ends not converged: with ``bridges`` given it takes no run again, is neither left out nor
    counted in the ended bound ('finding'), and the probe refuses (a level the loop of 1.6.6
    cannot settle is no finding), so the response, the group's methods item on the runs again
    left out included, is the response with the probe refused before any held solve."""
    body = {
        "project": as_body(beside_plugged_gate(_station(valve("V1", "check"), psv=True))),
        "pumpIds": ["PUa", "PUb"],
        "curve": "system",
    }
    reruns = Reruns(monkeypatch)
    log = _solves(monkeypatch)
    probed = post("/pump-group-curve", body)
    held = _held_take_no_run_again(log)
    assert any(s["available"] for s in held)
    first = next(s for s in log if not s["held"])
    assert first["rerun"] == "aside"  # the duty's point, solved first (F4-F1, F-1)
    [ended] = {s["before"][0] for s in held}
    assert ended[2] is not None  # the request's bound had ended before the probe
    outcomes = list(reruns.outcomes)
    assert "first_stands" in outcomes or "its_reason" in outcomes
    [duty] = [p for p in probed["systemPoints"] if p["isDuty"]]
    assert duty["reason"] == "not_converged", duty["message"]
    [item] = [i for i in probed["methods"]["items"] if "run again with bridge steps" in i]
    assert "was left out of" in item

    reruns.outcomes.clear()
    monkeypatch.setattr(sc, "_anchored_closed_cut", lambda *args, **kwargs: None)
    refused = post("/pump-group-curve", body)
    assert reruns.outcomes == outcomes
    for key in ("systemPoints", "limitPoints", "systemDutyCheck", "methods", "duty"):
        assert probed[key] == refused[key], key


def test_a_claiming_probe_first_in_a_request_leaves_the_bound_to_its_later_curves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge of B-closed and F4-F1: one request (``workers.run_solve``) of station_g2b's group
    system curve, whose duty's point, solved first, is probed and is 'lower' at G2b's foot, and
    then the pump's curve of the comb of no tees (V0 at Cv 1e-6 before the assigned flow), each of
    whose 5 points runs again and converges: the probe's held solves count nothing, so the
    request's bound is as no solve had run when the comb's curve starts, and that curve is the
    bare call's, point for point."""
    bare = system_curve(comb(0, 1.0e-6), "PU", num_points=5)
    reruns = Reruns(monkeypatch)
    log = _solves(monkeypatch)

    def work() -> Any:
        bound = solver_status.current_rerun_bound()
        assert bound is not None
        group = group_system_curve(_station(valve("V1", "check"), psv=True), ["PUa", "PUb"])
        counted = (bound.failed, bound.converged, bound.ended, bound.left_out)
        return group, counted, system_curve(comb(0, 1.0e-6), "PU", num_points=5)

    (group, counted, curve), _ = asyncio.run(workers.run_solve(_Connected(), "probe", work))
    [duty] = [p for p in group.system_points if p.is_duty]
    assert (duty.reason, duty.open_head_bound, duty.component_ids) == (
        "valve_at_switch",
        "lower",
        ["V1"],
    ), duty.message
    station = log[: log.index([s for s in log if s["held"]][-1]) + 1]
    _held_take_no_run_again(station)
    assert counted == (0, 0, None, 0)
    assert reruns.outcomes == ["converged"] * 5  # the comb's points' runs again, every one
    assert [api_point(p) for p in curve.points] == [api_point(p) for p in bare.points]


def _g2b_behind_gates(cv: float) -> Project:
    """G2b (``_g2b``) with R0's feed through two gates ZG1 and ZG2 of Cv ``cv`` in series, R0 ->
    L0 10 m -> ZG1 -> LG 1 m -> ZG2 -> LG2 1 m -> V1, the gates listed last, at Maximum iterations
    1000 (the merge of B-closed and F4-F1, its prover's MO-3). Between the gates is a node whose
    every link is a nearly closed valve; at the limit V1 is closed and R0's feed carries nothing,
    so G2b's foot stands (a pipe carrying no flow loses nothing, ``_foot_g2b``)."""
    data = as_body(_g2b())
    data["components"] += [
        valve(gate, "gate", resistance={"kind": "Cv", "value": cv}) for gate in ("ZG1", "ZG2")
    ]
    data["connections"] = [c for c in data["connections"] if c["id"] != "L0"] + [
        connection("L0", ("R0", "port_1"), ("ZG1", "inlet"), length=10.0),
        connection("LG", ("ZG1", "outlet"), ("ZG2", "inlet"), length=1.0),
        connection("LG2", ("ZG2", "outlet"), ("V1", "inlet"), length=1.0),
    ]
    data["settings"]["solverOptions"]["maxIterations"] = 1000
    return Project.model_validate(data)


def test_a_probe_claims_after_its_own_curve_s_runs_again_ended_the_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge of B-closed and F4-F1 (its prover's MO-3): through the API, a /system-curve
    request whose own earlier solves end its bound on the run again, and whose limit point's probe
    then claims. G2b behind two gates of Cv 1e-5 (``_g2b_behind_gates``): two of the curve's
    solves run again, each ending 'unresolved' (a status rule decided within the round-off of the
    EGLs), which ends the request's bound (its failed runs again outnumbering the converged ones
    by two), and later 'answer' solves are left out. The limit point's held solves, after every
    other solve, meet no bridgeable singular step, find the bound so ended, take no run again
    ('finding', ``bridges`` given), and leave it as they found it; the probe claims 'lower' at
    G2b's foot, the claim B-closed makes with F4's bound, which ended at the first failure."""
    reruns = Reruns(monkeypatch)
    log = _solves(monkeypatch)
    curve = post("/system-curve", {"project": as_body(_g2b_behind_gates(1.0e-5)), "pumpId": "PU"})
    assert reruns.outcomes == ["unresolved", "unresolved"]
    held = _held_take_no_run_again(log)
    assert not any(s["available"] for s in held)
    [ended] = {s["before"][0] for s in held}
    assert ended == (2, 0, "unresolved", 34)  # with either OpenBLAS kernel (measured)
    assert sum(s["bridge_rerun"] == "left_out" for s in log) == 34  # all before the probe
    [limit] = curve["limitPoints"]
    assert (limit["reason"], limit["openHeadBound"], limit["componentIds"]) == (
        "valve_at_switch",
        "lower",
        ["V1"],
    ), limit["message"]
    assert limit["head"] is None
    assert abs(limit["openHead"] - _foot_g2b()) <= _d6(_foot_g2b())


def test_solve_s_own_curves_make_no_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review's BC-R2: /solve keeps only the points of a pump's curve with a head, so a probe's
    finding there is thrown away and only its time spent: its own curves make none. G2b with D1 at
    0.024 m³/s, the 20th of /solve's 41 flows (0 to 1.2 × 0.04 m³/s), whose point there converges
    from no start: no held solve, and the curves and notes are the same, byte for byte, as with a
    probe at that point (made by forcing ``anchor``), which holds solves and changes nothing."""
    comps_net = _g2b().model_dump(by_alias=True, mode="json")
    for comp in comps_net["components"]:
        if comp["id"] == "D1":
            comp["flow"] = 0.024
    net = Project.model_validate(comps_net)
    held: list[int] = []
    real_pin = sc._pin

    def pin(*args: Any, **kwargs: Any) -> Any:
        held.append(1)
        return real_pin(*args, **kwargs)

    monkeypatch.setattr(sc, "_pin", pin)
    plain = solve_project(net, SolveOptions(include_system_curve=True))
    assert held == []
    solver = importlib.import_module("opensolve_pipe.services.solver")
    real_points = solver.system_curve_points

    def forced(*args: Any, **kwargs: Any) -> Any:
        kwargs["anchor"] = True
        return real_points(*args, **kwargs)

    monkeypatch.setattr(solver, "system_curve_points", forced)
    probed = solve_project(net, SolveOptions(include_system_curve=True))
    assert held, "the forced probe held no solve"
    assert plain.pump_results["PU"].model_dump_json() == probed.pump_results["PU"].model_dump_json()
    assert (
        plain.trace.elements["PU"].model_dump_json()
        == probed.trace.elements["PU"].model_dump_json()
    )
    # the same point through /system-curve: a vertical (so the probe acts there)
    at = system_curve(net, "PU", num_points=41).points[20]
    assert at.flow == pytest.approx(0.024, rel=1e-12)
    _claim(at, "lower", ("V1",))


def test_a_failing_witness_level_refuses_both(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review's BC-R8: 'both' only where no level tried failed or ended unknown. E's probe
    holds at its first level (the discharge's elevation) and then tries V1's switch for its
    witness; where that solve ends unknown (made so here: it is reported as not converged with no
    finding), the point keeps 'not converged', where as prototyped it claimed 'both' from the
    first level."""
    _claim(_alone(_e()), "both", ("V1",))
    real_pin, real_run = sc._pin, sc.run_outer_loop
    pinned: list[int] = []

    def pin(*args: Any, **kwargs: Any) -> Any:
        built = real_pin(*args, **kwargs)
        pinned.append(id(built))
        return built

    def run(built: Any, **kwargs: Any) -> Any:
        state = real_run(built, **kwargs)
        if len(pinned) >= 2 and id(built) == pinned[1]:
            return dataclasses.replace(state, converged=False)
        return state

    monkeypatch.setattr(sc, "_pin", pin)
    monkeypatch.setattr(sc, "run_outer_loop", run)
    point = _alone(_e())
    assert len(pinned) >= 2, "no witness level tried"
    assert point.reason is not None
    assert point.reason.code == "not_converged", point.message


def test_the_published_descriptions_say_what_a_probe_claims() -> None:
    """The review's BC-R6: the descriptions the web reads (the OpenAPI schema) say what a probe's
    claim is: the reason's valve_at_switch (a held side, the elements named closed or open, a
    bisected foot, 'both' at the limit or its floor alone, the message's clause), componentIds'
    order, openHead (a foot within 0.5 % or 0.01 m), openHeadBound ('both' not only at a floor
    equal to the limit) and limitPoints (a point that did not converge can be a vertical). Each
    said before only what a converged point's tests give."""
    point = SystemCurvePoint.model_json_schema()["properties"]
    reason = point["reason"]["description"]
    assert (
        "Where no solve from the network's starts converges at the flow limit or its floor, the "
        "cut passing nothing"
    ) in reason
    assert "that side is held at fixed levels as a reservoir would hold it" in reason
    assert "passing no flow open, closed or at their settings" in reason
    assert "found to within 0.5 % or 0.01 m" in reason
    assert "at a floor equal to the limit or at the limit or its floor alone" in reason
    assert "'(no solve from the network's starts converged here: …)'" in reason
    assert (
        "valve_at_switch at the flow limit or its floor: in id order"
        in (point["componentIds"]["description"])
    )
    assert (
        "the lowest head that holds ('lower'; the highest, 'upper'), found to within 0.5 %"
        in (point["openHead"]["description"])
    )
    assert (
        "or, where no solve from the network's starts converged there, at the limit or its "
        in (point["openHeadBound"]["description"])
    )
    limits = SystemCurveResponse.model_json_schema()["properties"]["limitPoints"]["description"]
    assert (
        "Where no solve from the network's starts converges at a limit point whose cut passes "
        "nothing, the side of the pump the closed cut frees is held at fixed levels, after every "
        "other point of the request"
    ) in limits
    assert "a limit point whose solve does not converge and is not so shown says so" in limits


def test_the_held_port_passes_no_flow_within_qtol() -> None:
    """A level holds where the held port passes at most the solve's flow tolerance, Qtol (the
    status rules' 10⁻⁸ m³/s) or its resolution (``_flow_tolerance``): the probe's state for G2b
    at its foot takes no flow from the held level to within it."""
    assert QTOL == 1.0e-8
    net = _g2b()
    built = build_network(net, fluid_properties(net.fluid))
    options = net.settings.solver_options
    discharge = built.network.node_index[built.pumps["PU"].discharge]
    state = run_outer_loop(
        sc._pin(built, discharge, _alone(net).reason.open_head + 20.0 - h(Q)),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows={"PU": Q},
        search=False,
    )
    assert state.converged
    taken = sum(
        float(state.gga.flows[k.index]) * (1.0 if k.end == discharge else -1.0)
        for k in built.network.links
        if discharge in (k.start, k.end)
    )
    assert abs(taken) <= sc._flow_tolerance(state)


def test_the_methods_summary_says_how_a_closed_cut_is_held() -> None:
    """CLAUDE.md D10: the methods summary's system-curve item (the Pumps section, in every solve's
    summary) says how a point that converges from no start is held, what holds and what does not
    (the second review of B-closed, BC2-A1: a level that ends without converging does not fail
    where the loop closed an element beside the held side's assigned flow that the flow would
    open), what is claimed and every
    refusal (W4), the spans from the port's elevation and from the holding head (W4), the
    request's allowance (``ANCHOR_SOLVES``, the review's BC-R1, its total per request) and order,
    and the FCV of setpoint 0, in numbers, not D6 or Qtol (BC-R4's lesson for the methods text);
    the group system curve's item says the same of a station's side, with its refusals (W11)."""
    state = solve_project(_g2b(), SolveOptions(include_system_curve=False))
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    [item] = [i for i in section.items if i.startswith("System curve of a pump:")]
    assert (
        "At the limit or its floor, where the cut passes nothing and the point's solve converges "
        "from no start (the status rules close the cut, and nothing fixes the pressure on one side "
        "of the pump), that side's port is held at fixed levels as a reservoir would hold it, each "
        "a solve from the initial state by the outer loop as 1.6.6 ran it (searching no pump's "
        "head balance for a crossing, running no solve again): its elevation first, then the "
        "levels at which an element bordering its part, or a PRV or PSV in it, reaches its switch, "
        "bisected, then levels doubling from 0.01 m within 1,000 m × max(1, |the elevation| × "
        "0.001); a level where the held port passes no flow (the status rules' 1e-08 m³/s, or the "
        "solve's flow resolution) is a steady state of the network, and one does not hold where "
        "the port passes more, or where the solve ends with no steady state on that side."
    ) in item
    assert (  # BC2-A1: with assigned flows, the loop's own closures (G2b has one, D1)
        "Where the pump's side is held at fixed levels (above), a level whose solve ends with no "
        "steady state on that side shows nothing where the status rules closed, between an "
        "assigned flow there and a fixed level, an element that the flow would open (a check or "
        "relief valve, a pump, an FCV of a setpoint, a PSV holding its inlet or a PRV its outlet "
        "on the flow's side), and no claim is made."
    ) in item
    assert (
        "From a level that holds, the move test shows the ray the bound's way and, where it shows "
        "the other way too (at a floor equal to the limit, on the floor's cut) and no level tried "
        "failed, any head holds; elsewhere the foot is found by halving between a level that holds "
        "and one that does not (searched by the switch levels below it, then levels doubling from "
        "0.5 % of the head or 0.01 m below it within 1,000 m × max(1, |head| × 0.001)), to within "
        "0.5 % of the head or 0.01 m, the flow the held port takes only growing past one that does "
        "not, the message quoting what that one showed."
    ) in item
    assert (
        "No claim is made at a floor equal to the limit but any head, where both ports or neither "
        "are left with no fixed level, where a level ends without converging otherwise, where no "
        "level holds, or none fails, within those spans, where one fails beyond one that holds, "
        "where the move test shows no ray from the level found, where a level tried for any head "
        "does not hold, where a pump group's duty lies past the foot, or past "
        f"{sc.ANCHOR_SOLVES} such solves for the request, these solves running after every other "
        "point of the request (none in a solve's own curves). In the move test an FCV of setpoint "
        "0 passes no flow whatever the heads at its ends."
    ) in item
    assert "D6" not in item
    assert "Qtol" not in item
    assert "|head| × 10⁻³" not in item  # W4: the first span runs from the port's elevation
    group = group_system_curve(_station(valve("V1", "check"), psv=True), ["PUa", "PUb"])
    [points] = [i for i in group.methods.items if i.startswith("Points: ")]
    assert (
        "Where such a point converges from no start because the status rules close the cut and "
        "nothing fixes the pressure on one side of the station, that side is held at fixed "
        "levels, as each pump's system curve holds its pump's, after every other point of the "
        f"curve and at most {sc.ANCHOR_SOLVES} such solves for the request, and the rise is "
        "undetermined where that shows it; no claim is made where a pump's system curve would "
        "make none (both sides of the station or neither left with no fixed level, a level that "
        "ends without converging for a cause outside the held side or beside an element the loop "
        "closed that the held side's own flow would open, no level holding or none failing "
        "within the span, one failing beyond one that holds, no ray shown, a level tried for any "
        "rise that does not hold, a one-sided rise at a least flow equal to the bound), nor where "
        "the duty's own rise lies past the foot, and in the move test an FCV of setpoint 0 passes "
        "no flow whatever the heads at its ends."
    ) in points


def test_the_methods_sentence_renders_its_numbers_from_the_constants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second review of B-closed's W5 (CLAUDE.md D8: cited, not typed): the system-curve
    item's probe sentences render the numbers the probe reads, the status rules' flow tolerance
    (``QTOL``), D6's allowance (``D6_RTOL``, ``D6_HEAD_FLOOR``), the level probe's span
    (``LEVEL_REACH``, ``LEVEL_REACH_RATE``) and the allowance (``ANCHOR_SOLVES``), as the same
    summary's "Status tolerances" item renders ``QTOL``: changed here, the sentence follows. As
    built they were typed ("10⁻⁸ m³/s", "0.01 m", "0.5 %", "1,000 m", "10⁻³")."""
    methods = importlib.import_module("opensolve_pipe.services.solver.methods")
    for name, value in (
        ("QTOL", 2.0e-8),
        ("D6_RTOL", 0.01),
        ("D6_HEAD_FLOOR", 0.02),
        ("LEVEL_REACH", 2000.0),
        ("LEVEL_REACH_RATE", 2.0e-3),
        ("ANCHOR_SOLVES", 32),
    ):
        monkeypatch.setattr(methods, name, value)
    state = solve_project(_g2b(), SolveOptions(include_system_curve=False))
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    [item] = [i for i in section.items if i.startswith("System curve of a pump:")]
    assert "then levels doubling from 0.02 m within 2,000 m × max(1, |the elevation| × 0.002)" in (
        item
    )
    assert "(the status rules' 2e-08 m³/s, or the solve's flow resolution)" in item
    assert "doubling from 1 % of the head or 0.02 m below it" in item
    assert "to within 1 % of the head or 0.02 m," in item
    assert "or past 32 such solves for the request" in item


def test_the_duty_check_s_description_says_a_closed_cut_agrees() -> None:
    """The second review of B-closed's W12 (older than the slice, which adds cases): the system
    duty check also agrees where the group system curve's point is vertical because its cut
    passes nothing (since 1.6.3 a check valve's closed cut, and since B-closed station_g2b's
    'lower' at G2b's foot), not only where a control valve sits at its switch, as its
    published description said."""
    from opensolve_pipe.models.pump_groups import PumpGroupSystemDutyCheck

    agrees = PumpGroupSystemDutyCheck.model_json_schema()["properties"]["agrees"]["description"]
    assert "because a control valve sits at its switch or a cut passes nothing" in agrees
    group = group_system_curve(_station(valve("V1", "check"), psv=True), ["PUa", "PUb"])
    check = group.system_duty_check
    assert check is not None
    assert check.agrees, check.message
    [duty] = [p for p in group.system_points if p.is_duty]
    assert (duty.reason, duty.component_ids) == ("valve_at_switch", ["V1"]), duty.message
