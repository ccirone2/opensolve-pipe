"""A system curve's point at its flow limit where every element across the cut passes no flow
(docs/proposals/loose-ends.md §2 SC-3; open-defects-2.md §7; CLAUDE.md D10).

At the flow limit (``flow_limit``) a cut whose elements each pass nothing that way (a check
valve, an FCV with nothing to pass, against the flow) bounds the forced flow by the assigned
flows alone: there each element passes exactly zero. Open at zero flow it loses nothing, and the
head across the pump is the one the solve finds; closed, it holds any higher pressure on the
pump's side (it passes no reverse flow), so where closing it leaves no reservoir or reference node
fixing the pressure between it and the pump, every head at or above that one holds at that flow.
The point is then undetermined (``valve_at_switch``, openHead the head with the elements open at
zero flow, openHeadBound 'lower'), so the curve turns vertical at the limit, through the
operating point of a pump that feeds a fixed demand beside a standby supply it keeps shut. On
1.6.2 the point gave that one lowest head, up to 40 m below the duty (the owner's photo of
2026-11-26 is the same picture). Where something else holds that pressure, nothing changes.

The networks: ``test_system_curve_limit_points._floor`` (R1 and R0 at 20 m, the pump into ideal
tee T1, a standby feed from R0 through V1 into T1, T1 to the assigned flow D1 of 0.02 m³/s), with
V1 a check valve, as recorded (an FCV of 0.005 m³/s) or a gate valve; with a second reservoir
holding T1; with the assigned flow a supply on the pump's suction side; and with two standby
feeds. The heads are closed forms written out here: the Darcy–Weisbach losses of the helpers'
pipes (``test_system_curve_reasons.pipe_loss``, f from ``fluids.friction.Colebrook``) plus the
reservoir levels; an element open at zero flow, a pipe carrying none and an ideal tee lose
nothing, and a reservoir without fittings has no entrance or exit loss (D10). The other numbers
are test inputs: the levels, the assigned flows, the ranges and the flows that are their sums.
"""

import importlib
import math
from typing import Any, Literal

import pytest

from opensolve_pipe.main import app
from opensolve_pipe.models.api import SolveOptions
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project, system_curve
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.status import QTOL, Status, run_outer_loop
from opensolve_pipe.services.solver.system_curve import FlowLimit, flow_limit, pump_forced

from .helpers import assigned_flow, connection, make_project, reservoir, tee
from .test_system_curve_limit_points import FLOOR_DEMAND, FLOOR_FCV, _alone, _floor, _grid
from .test_system_curve_reasons import (
    CHECK_RULE,
    CURVE,
    DENSITY,
    FCV_RULE,
    P_SET,
    PRV_RULE,
    SWITCH,
    G,
    pipe_loss,
    project,
    pump,
    valve,
)

# The package exports a function named system_curve, so the module is fetched by name.
sc = importlib.import_module("opensolve_pipe.services.solver.system_curve")

LIMIT = FLOOR_DEMAND
"""m³/s: the flow limit of every network here but the last two: D1's assigned flow (or S1's
supply), since the elements across the cut pass nothing that way. The default range is 0 to
0.048 m³/s in 41 flows 0.0012 m³/s apart; 0.02 is none of them."""


def _open_head(q: float = LIMIT) -> float:
    """The head across the pump at flow q into T1 with the standby element open at zero flow:
    T1 at R0's 20 m (V1's pipes carry nothing), so H = (20 + h_L2) − (20 − h_L1) = 2 h(q, 10 m)."""
    return 2.0 * pipe_loss(q, 10.0)


def _standby(element: dict[str, Any]) -> Project:
    """``_floor``'s network with ``element`` (id V1) in the FCV's place: R1 (20 m) -> L1 -> PU ->
    L2 -> T1; R0 (20 m) -> L0 -> V1 -> L3 -> T1's branch; T1 -> L4 -> D1 (0.02 m³/s); 10 m
    pipes."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        element,
        assigned_flow("D1", FLOOR_DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def _closed(
    names: str, head: float, *, rules: str = CHECK_RULE, plural: bool = False, w: str = "pump"
) -> str:
    """The message of a point whose elements across the cut pass no flow at the limit."""
    verb, it, them = ("pass", "they", "them") if plural else ("passes", "it", "it")
    noun = "rise across the station" if w == "station" else "head across the pump"
    return (
        f"the {noun} is undetermined: at this flow, the flow limit, {names} {verb} no flow "
        f"({rules}), so {it} could also be closed, with any {noun} at or above {head:.6g} m "
        f"(with {them} open at zero flow), and no reservoir or reference node fixes the pressure "
        f"between {them} and the {w}"
    )


def _assert_vertical(p: Any, ids: tuple[str, ...], open_head: float) -> None:
    """A point at the limit with no head: every head at or above ``open_head`` holds there."""
    assert (p.head, p.converged) == (None, False)
    r = p.reason
    assert r is not None, p.message
    assert (r.code, r.component_ids, r.open_head_bound) == ("valve_at_switch", ids, "lower")
    assert r.open_head == pytest.approx(open_head, rel=1e-5)
    assert (r.assigned_flow_node_ids, r.limit_flow, r.passed_flow, r.starts_tried) == (
        (),
        None,
        None,
        (),
    )
    assert p.npsh_available is None


# --------------------------------------------------------------------------- the vertical


def test_a_standby_check_valve_at_the_limit_is_a_vertical_through_the_duty() -> None:
    """SC-3's example: the pump feeds D1 and a check valve keeps R0 from taking anything back.
    The solve shuts the standby feed (V1 holds 39.8 m back) and runs the pump at D1's flow on its
    curve, 41 m at 0.02 m³/s (``test_system_curve_reasons.CURVE``). The limit point is at the
    limit, its head undetermined from the open head up, so the curve passes through the duty; on
    1.6.2 it gave 1.20 m alone. The grid is what the grid alone gives, and above the limit no
    steady state carries the flow, as before."""
    net = _standby(valve("V1", "check"))
    curve = system_curve(net, "PU")
    assert curve.points == _grid(net)
    assert LIMIT not in [p.flow for p in curve.points]
    [at] = curve.limit_points
    assert at.flow == LIMIT
    _assert_vertical(at, ("V1",), _open_head())
    assert at.reason is not None
    assert at.reason.open_head is not None
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    assert at == _alone(net, LIMIT)
    beyond = [p for p in curve.points if p.flow > LIMIT]
    assert beyond
    assert all(p.reason and p.reason.code == "beyond_limit" for p in beyond)
    # The solve: the pump at D1's flow and 41 m, V1 shut at zero flow; the duty is on the vertical.
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head == pytest.approx(41.0, rel=1e-9)
    assert state.valve_results["V1"].flow == 0.0
    assert duty.operating_head > at.reason.open_head + 30.0


def test_a_grid_flow_exactly_at_the_limit_is_the_vertical_too() -> None:
    """0 to 0.04 m³/s in five flows: 0.02 is a grid flow, so no limit point is added, and that
    grid point says the same as the limit point would (1.6.2: 1.20 m alone). Below it the
    standby feed passes flow and the points have heads; above it no steady state."""
    net = _standby(valve("V1", "check"))
    curve = system_curve(net, "PU", flow_min=0.0, flow_max=0.04, num_points=5)
    assert curve.limit_points == []
    assert [p.flow for p in curve.points] == [0.0, 0.01, 0.02, 0.03, 0.04]
    zero, low, at, *beyond = curve.points
    assert zero.head is not None
    assert low.head is not None
    _assert_vertical(at, ("V1",), _open_head())
    assert all(p.reason and p.reason.code == "beyond_limit" for p in beyond)
    # Warm from the points before it, the grid point is the finding of the point solved alone,
    # its open head the same to the solver's round-off (another start, CLAUDE.md D13).
    alone = _alone(net, LIMIT)
    assert alone.reason is not None
    assert at.reason is not None
    assert (alone.reason.code, alone.reason.component_ids, alone.reason.open_head_bound) == (
        at.reason.code,
        at.reason.component_ids,
        at.reason.open_head_bound,
    )
    assert alone.reason.open_head == pytest.approx(at.reason.open_head, rel=1e-12)


def test_the_solve_s_own_curve_leaves_out_a_flow_on_that_vertical() -> None:
    """A solve's system curve lists only the points with a head (``solve_project``), each
    started from the neighbouring point's solution and the first from the solve's. On 13 flows
    from 0 to 0.048 m³/s (1.2 × the curve's largest flow, 0.04), 0.004 m³/s apart, 0.02 is the
    sixth: the flow limit, where V1 passes nothing and the head is any at or above the open head,
    so it has none and is left out, and the pump's trace note counts it among those without a
    head (the METHOD_CHANGELOG 1.6.3 entry). The five flows below it have heads; the seven above
    are beyond the limit. On 1.6.2 the curve held 0.02 at 1.20 m: 6 of 13 flows, 7 without."""
    net = _standby(valve("V1", "check"))
    state = solve_project(net, SolveOptions(include_system_curve=True, system_curve_points=13))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert [p.flow for p in duty.system_curve] == pytest.approx(
        [0.0, 0.004, 0.008, 0.012, 0.016], abs=1e-15
    )
    assert all(p.head is not None for p in duty.system_curve)
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("System curve: ")]
    assert note.startswith("System curve: 5 of 13 flows from 0 to 0.048 m³/s ")
    assert note.endswith("; 8 have no head (POST /api/v1/system-curve gives each point's reason).")


def test_an_fcv_with_nothing_to_pass_at_the_limit_is_a_vertical() -> None:
    """``_floor`` as recorded: V1 an FCV of 0.005 m³/s. At the floor, 0.015 m³/s, V1 passes its
    setpoint, at its switch (any head at or below its open one, unchanged); at the limit,
    0.02 m³/s, it passes nothing, and closed it holds any higher head at T1: the limit point is a
    vertical from the open head up (1.6.2: 1.20 m alone). On a grid that holds 0.02 the grid
    point says the same, and only the floor is a limit point."""
    net = _floor()
    curve = system_curve(net, "PU")
    assert curve.points == _grid(net)
    floor, limit = curve.limit_points
    assert floor.reason is not None
    assert (floor.reason.code, floor.reason.open_head_bound) == ("valve_at_switch", "upper")
    open_floor = 2.0 * pipe_loss(floor.flow, 10.0) - 2.0 * pipe_loss(FLOOR_FCV, 10.0)
    assert floor.reason.open_head == pytest.approx(open_floor, rel=1e-5)
    assert limit.flow == LIMIT
    _assert_vertical(limit, ("V1",), _open_head())
    assert limit.reason is not None
    assert limit.reason.open_head is not None
    assert limit.message == _closed("FCV 'V1'", limit.reason.open_head, rules=FCV_RULE)
    assert limit == _alone(net, LIMIT)

    grid = system_curve(net, "PU", flow_min=0.0, flow_max=0.04, num_points=5)
    assert [p.flow for p in grid.limit_points] == [floor.flow]
    codes = [p.reason.code if p.reason else None for p in grid.points]
    assert codes == [
        "below_floor",
        "below_floor",
        "valve_at_switch",
        "beyond_limit",
        "beyond_limit",
    ]
    _assert_vertical(grid.points[2], ("V1",), _open_head())


def _suction_side() -> Project:
    """S1 supplies 0.02 m³/s into tee T0 before the pump; T0 -> L3 -> check valve V1 -> L4 -> R1
    (20 m), V1 passing flow to R1 only; T0 -> L1 -> PU -> L2 -> R2 (25 m); 10 m pipes. The pump can
    draw at most S1's supply: every way from its discharge back to its suction passes V1
    backwards."""
    comps = [
        assigned_flow("S1", -FLOOR_DEMAND),
        tee("T0"),
        valve("V1", "check"),
        reservoir("R1", level=20.0),
        pump(),
        reservoir("R2", level=25.0),
    ]
    conns = [
        connection("L0", ("S1", "port_1"), ("T0", "branch"), length=10.0),
        connection("L1", ("T0", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L3", ("T0", "run_inlet"), ("V1", "inlet"), length=10.0),
        connection("L4", ("V1", "outlet"), ("R1", "port_1"), length=10.0),
        connection("L2", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_check_valve_at_the_limit_on_the_suction_side() -> None:
    """The same on the pump's suction side: at S1's flow V1 passes nothing, and closed it holds
    any lower head at T0 (its outlet, at R1, above its inlet), which raises the head across the
    pump: any head at or above the open one, H = (25 + h_L2) − (20 − h_L1) = 5 + 2 h(0.02, 10 m),
    holds. The solve draws S1's supply at 41 m with V1 shut, on the vertical."""
    net = _suction_side()
    curve = system_curve(net, "PU")
    assert curve.points == _grid(net)
    [at] = curve.limit_points
    assert at.flow == LIMIT
    open_head = 25.0 - 20.0 + _open_head()
    _assert_vertical(at, ("V1",), open_head)
    assert at.reason is not None
    assert at.reason.open_head is not None
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head > at.reason.open_head + 30.0


def _two_standbys(r3: float) -> Project:
    """R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> D1 (0.02 m³/s); T1's branch <- L3 <- T2's run
    outlet; R0 (20 m) -> L0 -> check valve CA -> L5 -> T2's run inlet; R3 (level r3) -> L6 ->
    check valve CB -> L7 -> T2's branch; 10 m pipes."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        reservoir("R0", level=20.0),
        valve("CA", "check"),
        reservoir("R3", level=r3),
        valve("CB", "check"),
        assigned_flow("D1", FLOOR_DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L3", ("T2", "run_outlet"), ("T1", "branch"), length=10.0),
        connection("L0", ("R0", "port_1"), ("CA", "inlet"), length=10.0),
        connection("L5", ("CA", "outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("R3", "port_1"), ("CB", "inlet"), length=10.0),
        connection("L7", ("CB", "outlet"), ("T2", "branch"), length=10.0),
    ]
    return project(comps, conns)


@pytest.mark.parametrize(
    ("r3", "named"),
    [
        (20.0, ("CA", "CB")),  # both open at zero flow, T2 at their reservoirs' 20 m
        (15.0, ("CA",)),  # CB already shut, T2 above R3: only CA could also close
    ],
)
def test_two_standby_feeds_are_named_where_they_are_open(r3: float, named: tuple[str, ...]) -> None:
    """Two standby feeds into T2, each through a check valve: the cut is both, each passing
    nothing. Those open at zero flow at the limit are named (both, in id order, in the plural);
    one already shut by its rule (R3 below T2's 20 m) is not, being closed whatever the head
    above. Either way T2 sits at R0's 20 m and the open head is 2 h(0.02, 10 m) (L3 carries
    nothing)."""
    net = _two_standbys(r3)
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        LIMIT,
        [("CA", 0.0), ("CB", 0.0)],
    )
    [at] = system_curve(net, "PU").limit_points
    _assert_vertical(at, named, _open_head())
    assert at.reason is not None
    assert at.reason.open_head is not None
    if len(named) == 2:
        words = "check valve 'CA' and check valve 'CB'"
        assert at.message == _closed(words, at.reason.open_head, plural=True)
    else:
        assert at.message == _closed("check valve 'CA'", at.reason.open_head)


def test_the_group_system_duty_check_agrees_on_that_vertical() -> None:
    """A station of the one pump (S its suction, D its discharge, CLAUDE.md D21): its duty is the
    solve's, D1's flow at 41 m, which is the limit, so the duty's point, solved first from the
    case's solve, is the vertical from the open rise up, and the system duty check agrees with no
    single rise (open-defects-2.md §3 C2); on 1.6.2 the point's 1.20 m disagreed with the duty's
    41 m. No limit point is added at the duty's flow, which already stands for it."""
    net = _standby(valve("V1", "check"))
    sc = group_system_curve(net, ["PU"])
    assert sc.duty is not None
    assert sc.duty.flow == pytest.approx(LIMIT, rel=1e-9)
    [at] = [p for p in sc.system_points if p.is_duty]
    assert (at.head, at.reason, at.component_ids, at.open_head_bound) == (
        None,
        "valve_at_switch",
        ["V1"],
        "lower",
    )
    assert at.open_head == pytest.approx(_open_head(sc.duty.flow), rel=1e-5)
    assert at.message == _closed("check valve 'V1'", at.open_head, w="station")
    check = sc.system_duty_check
    assert check is not None
    assert (check.agrees, check.head) == (True, None)
    assert check.message.endswith(
        "the group system curve passes through the duty on its vertical part"
    )
    assert sc.limit_points == []


# --------------------------------------------------------------------------- nothing changes


def test_a_two_way_valve_in_its_place_keeps_the_single_head() -> None:
    """A gate valve in V1's place passes flow both ways, so R0 holds T1 whatever the pump does:
    no flow limit, and at D1's flow the gate passes nothing with T1 at R0's 20 m, one head,
    2 h(0.02, 10 m), as before."""
    net = _standby(valve("V1", "gate"))
    assert system_curve(net, "PU").limit_points == []
    p = _alone(net, LIMIT)
    assert p.reason is None, p.message
    assert p.head == pytest.approx(_open_head(), rel=1e-5)


def _held(r3: float) -> Project:
    """``_standby`` with a check valve, D1 moved to tee T2 after T1 (T1 -> L4 -> T2 -> L5 -> D1),
    and R3 (level r3) on T2's run outlet (T2 -> L6 -> R3): R3 holds T1 through L4 and L6."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        valve("V1", "check"),
        tee("T2"),
        assigned_flow("D1", FLOOR_DEMAND),
        reservoir("R3", level=r3),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L5", ("T2", "branch"), ("D1", "port_1"), length=10.0),
        connection("L6", ("T2", "run_outlet"), ("R3", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_reservoir_on_another_way_keeps_the_single_head() -> None:
    """R3 at 30 m holds T1 through another way: no flow limit. At D1's flow L6 carries nothing,
    T2 is at 30 m and T1 above R0, so V1 is shut at zero flow, and the head is one,
    H = (30 + h_L4 + h_L2) − (20 − h_L1) = 10 + 3 h(0.02, 10 m), as before."""
    net = _held(30.0)
    assert system_curve(net, "PU").limit_points == []
    p = _alone(net, LIMIT)
    assert p.reason is None, p.message
    assert p.head == pytest.approx(10.0 + 3.0 * pipe_loss(LIMIT, 10.0), rel=1e-5)


def test_the_test_is_the_pressure_between_them_and_the_pump() -> None:
    """The rule's own test, on a state it would otherwise name: R3 set so that T1 sits at R0's
    20 m at D1's flow (r3 = 20 − h(0.02, 10 m), L6 carrying nothing), so V1 is open at zero flow.
    Closing V1 leaves R3 fixing T1's pressure through L4 and L6: there is no finding, even for a
    cut that names V1 with nothing passed (a bound built here, the network having none), and
    the head stays the one the solve finds."""
    net = _held(20.0 - pipe_loss(LIMIT, 10.0))
    built = build_network(net, fluid_properties(net.fluid))
    options = net.settings.solver_options
    outer = run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows={"PU": LIMIT},
    )
    assert outer.converged, outer.message
    v1 = outer.controls["V1"]
    assert v1.status is Status.OPEN
    assert abs(float(outer.gga.flows[v1.link])) <= QTOL
    cut = FlowLimit(LIMIT, ((v1, 0.0),), 3)
    assert sc._closed_at_limit(built, outer, pump_forced(built, "PU"), cut, 1.0) is None


# --------------------------------------------------------------------------- at its setting

PSV_RULE = (
    "a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall below "
    "its setting"
)
P_PRV = 100_000.0
"""Pa: a PRV's setpoint (test input), 10.2 m of head at z = 0 with the helpers' fluid, below
R0's 20 m: fed from R0, it throttles."""
P_PSV = 150_000.0
"""Pa: a PSV's setpoint (test input), 15.3 m of head at z = 0, above R3's 10 m."""


def _setting_head(p_set: float) -> float:
    """The head a PRV holds its outlet at, or a PSV its inlet, at z = 0 with no flow in the pipe
    there (no velocity head): p_set/(ρg), the helpers' fluid (998 kg/m³) and scipy's g."""
    return p_set / (DENSITY * G)


def _at_setting(
    names: str, head: float, *, rules: str, plural: bool = False, w: str = "pump"
) -> str:
    """``_closed``'s message for elements active at their settings, passing no flow."""
    verb, it, them = ("pass", "they", "them") if plural else ("passes", "it", "it")
    noun = "rise across the station" if w == "station" else "head across the pump"
    setting = "them at their settings" if plural else "it at its setting"
    return (
        f"the {noun} is undetermined: at this flow, the flow limit, {names} {verb} no flow "
        f"({rules}), so {it} could also be closed, with any {noun} at or above {head:.6g} m "
        f"(with {setting}, passing no flow), and no reservoir or reference node fixes the "
        f"pressure between {them} and the {w}"
    )


def test_a_prv_at_its_setting_passing_no_flow_is_a_vertical() -> None:
    """``_standby`` with a PRV V1 set to P_PRV in the check valve's place (the skeptics' network
    B, a PRV-fed standby from a main): at D1's flow it passes nothing, active, holding its outlet
    and so T1 (L3 carries nothing, the tee ideal) at its setting head; closed, it holds any higher
    head at T1 (its rule keeps a closed PRV closed while its outlet is above its setting). So
    every head at or above H = p_set/(ρg) − 20 + 2 h(0.02, 10 m) holds, the curve is vertical
    there and the solve's duty, 41 m on the pump's curve with V1 shut, is on it. On the first
    1.6.3 build the PRV, active rather than open, was passed over and the point kept that one
    head."""
    net = _standby(valve("V1", "prv", setpoint=P_PRV))
    open_head = _setting_head(P_PRV) - 20.0 + _open_head()
    curve = system_curve(net, "PU")
    assert curve.points == _grid(net)
    [at] = curve.limit_points
    assert at.flow == LIMIT
    _assert_vertical(at, ("V1",), open_head)
    assert at.reason is not None
    assert at.reason.open_head is not None
    assert at.message == _at_setting("PRV 'V1'", at.reason.open_head, rules=PRV_RULE)
    assert at == _alone(net, LIMIT)
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head == pytest.approx(41.0, rel=1e-9)
    assert abs(state.valve_results["V1"].flow) <= QTOL
    assert duty.operating_head > at.reason.open_head + 40.0
    # The group endpoint's duty point says the same in the station's words.
    group = group_system_curve(net, ["PU"])
    [point] = [p for p in group.system_points if p.is_duty]
    assert (point.head, point.reason, point.component_ids, point.open_head_bound) == (
        None,
        "valve_at_switch",
        ["V1"],
        "lower",
    )
    assert point.open_head is not None
    assert point.message == _at_setting("PRV 'V1'", point.open_head, rules=PRV_RULE, w="station")
    assert group.system_duty_check is not None
    assert group.system_duty_check.agrees


def _psv_suction() -> Project:
    """S1 supplies 0.02 m³/s into tee TS, TS -> L1 -> PU -> L2 -> R2 (30 m); TS -> LV -> PSV V1
    (P_PSV) -> LR -> R3 (10 m); 10 m pipes (the skeptics' network P2). The pump can draw at most
    S1's supply: V1 passes no reverse flow from R3."""
    comps = [
        assigned_flow("S1", -FLOOR_DEMAND),
        tee("TS"),
        pump(),
        reservoir("R2", level=30.0),
        valve("V1", "psv", setpoint=P_PSV),
        reservoir("R3", level=10.0),
    ]
    conns = [
        connection("LS", ("S1", "port_1"), ("TS", "branch"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
        connection("LV", ("TS", "run_inlet"), ("V1", "inlet"), length=10.0),
        connection("LR", ("V1", "outlet"), ("R3", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_psv_at_its_setting_on_the_suction_side_is_a_vertical() -> None:
    """On the suction side: at S1's flow PSV V1 passes nothing, active, holding its inlet and so
    TS (LV carries nothing) at its setting head; closed, it holds any lower head at TS (its rule
    keeps a closed PSV closed while its inlet is below its setting), which raises the head
    across the pump: every head at or above H = (30 + h_L2) − (p_set/(ρg) − h_L1) =
    30 − p_set/(ρg) + 2 h(0.02, 10 m) holds."""
    net = _psv_suction()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    open_head = 30.0 - _setting_head(P_PSV) + _open_head()
    _assert_vertical(at, ("V1",), open_head)
    assert at.reason is not None
    assert at.reason.open_head is not None
    assert at.message == _at_setting("PSV 'V1'", at.reason.open_head, rules=PSV_RULE)
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head > at.reason.open_head + 10.0


# --------------------------------------------------------------------------- a bounded range


S3_SUPPLY = 0.01
"""m³/s: an assigned supply (test input) fed through a PRV into the part the cut closes off."""
P_VP = 300_000.0
"""Pa: that PRV's setpoint (test input), 30.7 m of head at z = 0."""


def _bounded_discharge() -> Project:
    """The skeptics' network Q1: R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> T2 -> L6 -> D1
    (0.03 m³/s); R0 (20 m) -> L0 -> check valve V1 -> L3 -> T1's branch; S3 (supply S3_SUPPLY)
    -> L7 -> PRV VP (P_VP) -> L8 -> T2's branch; ideal tees, 10 m pipes. The flow limit is
    0.03 − 0.01 = 0.02 m³/s, at V1."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        reservoir("R0", level=20.0),
        valve("V1", "check"),
        assigned_flow("D1", FLOOR_DEMAND + S3_SUPPLY),
        assigned_flow("S3", -S3_SUPPLY),
        valve("VP", "prv", setpoint=P_VP),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L7", ("S3", "port_1"), ("VP", "inlet"), length=10.0),
        connection("L8", ("VP", "outlet"), ("T2", "branch"), length=10.0),
    ]
    return project(comps, conns)


def test_a_prv_feeding_the_part_closed_off_bounds_the_range_so_the_head_stays() -> None:
    """At the limit V1 is open at zero flow, T1 at R0's 20 m, and H = 2 h(0.02, 10 m). Closed,
    V1 would let T1 rise by any Δ ≥ 0, but S3's supply has only VP to pass through, and VP passes
    it only while its outlet is at or below its setting: EGL at VP's outlet = 20 + Δ −
    h(0.02, L4) + h(0.01, L8) ≤ p_set/(ρg) + Htol (its rule: an open PRV turns active there, which
    would then hold T2, and so T1, at the setting; above it it passes nothing, and S3's supply has
    no steady state). So only the heads from H to H + Δ_top hold, Δ_top = p_set/(ρg) − 20 +
    h(0.02, 10 m) − h(0.01, 10 m) ≈ 11.2 m (the velocity head of L8 at 0.01 m³/s aside): a
    segment, not a ray, and no one-sided bound says it. The point keeps its one head, as on
    1.6.2 (the skeptics' finding on the first 1.6.3 build, which drew a vertical to the top of
    the plot)."""
    net = _bounded_discharge()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        pytest.approx(LIMIT, rel=1e-12),
        [("V1", 0.0)],
    )
    top = _setting_head(P_VP) - 20.0 + pipe_loss(LIMIT, 10.0) - pipe_loss(S3_SUPPLY, 10.0)
    assert 10.0 < top < 12.0
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == pytest.approx(LIMIT, rel=1e-12)
    assert at.reason is None, at.message
    assert at.head == pytest.approx(_open_head(), rel=1e-5)


def _bounded_suction() -> Project:
    """The skeptics' network Q2: S1 (supply 0.03 m³/s) -> LS -> TS -> L0 -> TP -> L1 -> PU -> L2
    -> R2 (30 m); TS -> LV -> check valve V1 -> LR -> R3 (10 m); TP -> LP -> PSV VS (P_SET,
    5.1 m) -> LB -> B (0.01 m³/s); ideal tees, 10 m pipes. The flow limit is 0.03 − 0.01 =
    0.02 m³/s, at V1."""
    comps = [
        assigned_flow("S1", -(FLOOR_DEMAND + S3_SUPPLY)),
        tee("TS"),
        tee("TP"),
        pump(),
        reservoir("R2", level=30.0),
        valve("V1", "check"),
        reservoir("R3", level=10.0),
        valve("VS", "psv", setpoint=P_SET),
        assigned_flow("B", S3_SUPPLY),
    ]
    conns = [
        connection("LS", ("S1", "port_1"), ("TS", "branch"), length=10.0),
        connection("L0", ("TS", "run_outlet"), ("TP", "run_inlet"), length=10.0),
        connection("L1", ("TP", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
        connection("LV", ("TS", "run_inlet"), ("V1", "inlet"), length=10.0),
        connection("LR", ("V1", "outlet"), ("R3", "port_1"), length=10.0),
        connection("LP", ("TP", "branch"), ("VS", "inlet"), length=10.0),
        connection("LB", ("VS", "outlet"), ("B", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_psv_fed_from_the_part_closed_off_bounds_the_range_so_the_head_stays() -> None:
    """The same on the suction side. At the limit V1 is open at zero flow, TS at R3's 10 m, and
    H = (30 + h(0.02, L2)) − (10 − h(0.03, L0) − h(0.02, L1)) = 20 + 2 h(0.02, 10 m) +
    h(0.03, 10 m). Closed, V1 would let TS fall by any Δ ≥ 0, but VS passes B's demand only while
    its inlet stays at or above its setting: 10 − Δ − h(0.03, L0) − h(0.01, LP) ≥ p_set/(ρg) −
    Htol (an open PSV turns active below it). So only Δ up to about 10 − 5.1 − 1.6 ≈ 3.3 m holds
    (the velocity head at VS's inlet aside), a segment: the point keeps its one head."""
    net = _bounded_suction()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        pytest.approx(LIMIT, rel=1e-12),
        [("V1", 0.0)],
    )
    top = 10.0 - pipe_loss(LIMIT + S3_SUPPLY, 10.0) - pipe_loss(S3_SUPPLY, 10.0)
    assert 2.0 < top - _setting_head(P_SET) < 5.0
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == pytest.approx(LIMIT, rel=1e-12)
    assert at.reason is None, at.message
    head = 20.0 + _open_head() + pipe_loss(LIMIT + S3_SUPPLY, 10.0)
    assert at.head == pytest.approx(head, rel=1e-5)


LOW_CURVE = [(0.0, 10.0), (0.02, 0.5), (0.03, 0.1)]
"""A pump curve (test input) through 0.5 m at 0.02 m³/s: below the open head at the limit."""


def _floor_at_the_limit() -> Project:
    """The skeptics' network H2: R1 (20 m) -> LA -> check valve CVa -> LB -> TS's run inlet; S1
    supplies 0.02 m³/s into TS's branch; TS -> L1 -> PU -> L2 -> T1; R0 (20 m) -> L0 -> check
    valve V1 -> L3 -> T1's branch; T1 -> L4 -> D1 (0.02 m³/s); ideal tees, 10 m pipes, the pump
    on LOW_CURVE. The pump passes at most D1's flow (V1 passes nothing back) and at least S1's
    (CVa passes nothing back): the floor is the limit, 0.02 m³/s."""
    comps = [
        reservoir("R1", level=20.0),
        valve("CVa", "check"),
        tee("TS"),
        assigned_flow("S1", -FLOOR_DEMAND),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        valve("V1", "check"),
        assigned_flow("D1", FLOOR_DEMAND),
    ]
    conns = [
        connection("LA", ("R1", "port_1"), ("CVa", "inlet"), length=10.0),
        connection("LB", ("CVa", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LS", ("S1", "port_1"), ("TS", "branch"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    library = [{"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in LOW_CURVE]}]
    return make_project(comps, conns, pump_library=library)


def test_where_the_floor_is_the_limit_every_head_holds() -> None:
    """At 0.02 m³/s both V1 and CVa pass nothing, each open at zero flow: TS and T1 at the
    reservoirs' 20 m, H = 2 h(0.02, 10 m). Closing V1 lets T1 rise (any higher head), closing
    CVa lets TS rise (any lower head), each from that one state: every head holds there. 1.6.3 to
    1.6.6 kept the one head, no one-sided bound saying it; since 1.6.7 the point says so
    (openHeadBound 'both', docs/proposals/solver-limits.md §6.2 B1-4), naming both. The case's
    duty, 0.5 m on LOW_CURVE with CVa shut, is one of those heads: the group system duty check
    agrees, any rise holding, where 1.6.3 to 1.6.6 said the station alone sets the level there.
    Pinned by /solve at heads on both sides: ``test_system_curve_bounds``."""
    net = _floor_at_the_limit()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert limit.floor is not None
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        LIMIT,
        [("V1", 0.0)],
    )
    assert (limit.floor.flow, [(c.component_id, cap) for c, cap in limit.floor.elements]) == (
        LIMIT,
        [("CVa", 0.0)],
    )
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    assert (at.head, at.converged) == (None, False)
    r = at.reason
    assert r is not None, at.message
    assert (r.code, set(r.component_ids), r.open_head_bound) == (
        "valve_at_switch",
        {"CVa", "V1"},
        "both",
    )
    assert r.open_head == pytest.approx(_open_head(), rel=1e-5)
    group = group_system_curve(net, ["PU"])
    assert group.duty is not None
    assert group.duty.flow == pytest.approx(LIMIT, rel=1e-9)
    assert group.duty.head == pytest.approx(0.5, rel=1e-6)
    [point] = [p for p in group.system_points if p.is_duty]
    assert (point.head, point.reason, point.open_head_bound) == (None, "valve_at_switch", "both")
    check = group.system_duty_check
    assert check is not None
    assert check.agrees, check.message
    assert check.head is None
    assert "any rise holds there" in check.message
    assert "the group system curve passes through the duty on its vertical part" in check.message


TWO_FLOAT_CURVE = [(0.0, 20.0), (0.02, 15.0), (0.04, 5.0)]
"""A pump curve (test input) through 15 m at 0.02 m³/s: below the open head at the limit."""


def _two_floating(unrelated: Literal["none", "first", "last"] = "none") -> Project:
    """The skeptics' second review's network (2026-11-28): S1 supplies 0.02 m³/s -> LA -> check
    valve CS -> LB -> TS's run inlet; TS's branch -> LC -> overflow check valve CO -> LD -> R7
    (15 m); TS -> L1 -> PU -> L2 -> TD; TD -> LE -> PRV PR (200 kPa) -> LF -> D1 (0.02 m³/s);
    TD's branch -> LG -> fill check valve CD -> LH -> R17 (40 m); ideal tees, 10 m pipes, the pump
    on TWO_FLOAT_CURVE. The pump passes at most S1's supply (CO passes nothing back into TS), so
    the limit is 0.02 m³/s; D1 sits behind the PRV, so ``flow_limit`` finds no floor, though D1
    also needs that flow. ``unrelated``: with a branch apart from the pump, listed before or
    after it (the skeptics' fourth review, 2026-11-29): R8 (50 m) -> M1 -> FCV FX (0.01 m³/s)
    -> M2 -> T5; T5 -> M3 -> D2 (0.01 m³/s); R5 (30 m) -> M5 -> check valve E3 -> M4 -> T5's
    branch."""
    extra_comps: list[dict[str, Any]] = [
        reservoir("R8", level=50.0),
        valve("FX", "fcv", setpoint=0.01),
        tee("T5"),
        assigned_flow("D2", 0.01),
        valve("E3", "check"),
        reservoir("R5", level=30.0),
    ]
    extra_conns = [
        connection("M1", ("R8", "port_1"), ("FX", "inlet"), length=10.0),
        connection("M2", ("FX", "outlet"), ("T5", "run_inlet"), length=10.0),
        connection("M3", ("T5", "run_outlet"), ("D2", "port_1"), length=10.0),
        connection("M4", ("T5", "branch"), ("E3", "outlet"), length=10.0),
        connection("M5", ("E3", "inlet"), ("R5", "port_1"), length=10.0),
    ]
    comps = [
        assigned_flow("S1", -FLOOR_DEMAND),
        valve("CS", "check"),
        tee("TS"),
        valve("CO", "check"),
        reservoir("R7", level=15.0),
        pump(),
        tee("TD"),
        valve("PR", "prv", setpoint=200_000.0),
        assigned_flow("D1", FLOOR_DEMAND),
        valve("CD", "check"),
        reservoir("R17", level=40.0),
    ]
    conns = [
        connection("LA", ("S1", "port_1"), ("CS", "inlet"), length=10.0),
        connection("LB", ("CS", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LC", ("TS", "branch"), ("CO", "inlet"), length=10.0),
        connection("LD", ("CO", "outlet"), ("R7", "port_1"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("TD", "run_inlet"), length=10.0),
        connection("LE", ("TD", "run_outlet"), ("PR", "inlet"), length=10.0),
        connection("LF", ("PR", "outlet"), ("D1", "port_1"), length=10.0),
        connection("LG", ("TD", "branch"), ("CD", "inlet"), length=10.0),
        connection("LH", ("CD", "outlet"), ("R17", "port_1"), length=10.0),
    ]
    if unrelated == "first":
        comps, conns = extra_comps + comps, extra_conns + conns
    elif unrelated == "last":
        comps, conns = comps + extra_comps, conns + extra_conns
    library = [
        {"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in TWO_FLOAT_CURVE]}
    ]
    return make_project(comps, conns, pump_library=library)


def _two_floating_head() -> float:
    """H at the limit with CO and CD open at zero flow (their pipes carry nothing): TS at R7's 15
    m and TD at R17's 40 m, so H = (40 + h_L2) − (15 − h_L1) = 25 + 2 h(0.02, 10 m)."""
    return 25.0 + _open_head()


def test_a_second_element_passing_nothing_on_the_other_side_keeps_the_head() -> None:
    """At 0.02 m³/s CO, across the limit's cut, passes nothing; closed, it lets TS fall (any
    higher head). CD passes nothing too; closed, it lets TD fall (any lower head): TD then feeds
    only the PRV, which passes D1's flow at any inlet level above its setting. Since 1.6.7 the
    least cut sees D1's demand behind the PRV, so CD's cut is a floor equal to the limit
    (docs/proposals/solver-limits.md §6.2 B1-1; the second 1.6.3 build's floor test saw none).
    Heads below the one solved hold as well as heads above (the case's own solve, 15 m on the
    pump's curve with CD shut and the PRV active, is one), but the move down meets the PRV active
    at its setting, its inlet falling, which the move engine takes as one that may change (it
    opens): no ray is shown that way, and the point keeps its one head, a conservative refusal
    where 'both' is the truth (the review of B1-4: /solve holds the flow at heads from 1 to 25 m;
    pinned in ``test_system_curve_bounds``). The group system duty check says the station alone
    sets the level there (1.6.2's words), not that the duty is off a vertical."""
    net = _two_floating()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        LIMIT,
        [("CO", 0.0)],
    )
    assert limit.floor is not None
    assert (limit.floor.flow, [(c.component_id, cap) for c, cap in limit.floor.elements]) == (
        LIMIT,
        [("CD", 0.0)],
    )
    at = _alone(net, LIMIT)
    assert at.reason is None, at.message
    assert at.head == pytest.approx(_two_floating_head(), rel=1e-5)
    [point] = system_curve(net, "PU").limit_points
    assert point.reason is None, point.message
    assert point.head == pytest.approx(_two_floating_head(), rel=1e-5)
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head == pytest.approx(15.0, rel=1e-6)
    assert abs(state.valve_results["CD"].flow) <= QTOL
    assert state.valve_results["PR"].state == "active"
    group = group_system_curve(net, ["PU"])
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert "the station alone sets the level there" in check.message
    assert "vertical part" not in check.message


@pytest.mark.parametrize("unrelated", ["first", "last"])
def test_an_unrelated_branch_listed_first_or_last_changes_nothing(
    unrelated: Literal["first", "last"],
) -> None:
    """``_two_floating`` with a branch apart from the pump. With E3 closed in the trial, the inner
    solve's topology check stops at FX, whose outlet's part holds D2 and reaches no fixed head,
    where FX comes first in link order, and lists FX only. The third and fourth 1.6.3 builds read
    the forced link's absence as 'determined' and drew a one-sided vertical (the skeptics' fourth
    review). The test now decides from the trial's parts (``_anchored``), so the point keeps its
    one head in either order, as without the branch."""
    net = _two_floating(unrelated)
    at = _alone(net, LIMIT)
    assert at.reason is None, at.message
    assert at.head == pytest.approx(_two_floating_head(), rel=1e-5)
    check = group_system_curve(net, ["PU"]).system_duty_check
    assert check is not None
    assert not check.agrees
    assert "vertical part" not in check.message


def _psv_loop() -> Project:
    """The skeptics' fourth review's second network: ``_two_floating``'s suction; PU -> L2 -> TD;
    TD -> LE -> PSV PS (342 kPa) -> LF -> T2, beside a 300 m pipe LP from TD's branch to T2's
    branch; T2 -> LG -> T3 -> LH -> D1 (0.02 m³/s); T3's branch -> LI -> check valve E2 -> LJ ->
    R5 (30 m). The limit is S1's supply (CO passes nothing back into TS), and the floor D1's
    demand (E2 passes nothing back from T3)."""
    comps = [
        assigned_flow("S1", -FLOOR_DEMAND),
        valve("CS", "check"),
        tee("TS"),
        valve("CO", "check"),
        reservoir("R7", level=15.0),
        pump(),
        tee("TD"),
        valve("PS", "psv", setpoint=342_000.0),
        tee("T2"),
        tee("T3"),
        assigned_flow("D1", FLOOR_DEMAND),
        valve("E2", "check"),
        reservoir("R5", level=30.0),
    ]
    conns = [
        connection("LA", ("S1", "port_1"), ("CS", "inlet"), length=10.0),
        connection("LB", ("CS", "outlet"), ("TS", "run_inlet"), length=10.0),
        connection("LC", ("TS", "branch"), ("CO", "inlet"), length=10.0),
        connection("LD", ("CO", "outlet"), ("R7", "port_1"), length=10.0),
        connection("L1", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("TD", "run_inlet"), length=10.0),
        connection("LE", ("TD", "run_outlet"), ("PS", "inlet"), length=10.0),
        connection("LF", ("PS", "outlet"), ("T2", "run_inlet"), length=10.0),
        connection("LP", ("TD", "branch"), ("T2", "branch"), length=300.0),
        connection("LG", ("T2", "run_outlet"), ("T3", "run_inlet"), length=10.0),
        connection("LH", ("T3", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("LI", ("T3", "branch"), ("E2", "inlet"), length=10.0),
        connection("LJ", ("E2", "outlet"), ("R5", "port_1"), length=10.0),
    ]
    library = [
        {"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in TWO_FLOAT_CURVE]}
    ]
    return make_project(comps, conns, pump_library=library)


def test_a_valve_held_against_a_part_nothing_fixes_anchors_nothing() -> None:
    """At 0.02 m³/s, with E2 closed, PS holds its inlet's level, but its outlet's part, joined
    to the inlet's by LP, reaches no fixed head. So the hold fixes nothing: the discharge's part
    can fall with E2 shut (T2 falls, LP takes more, PS less), and heads below the one solved hold
    (the case's own solve, 15 m on the pump's curve, is one). The inner solve's check listed PS,
    not the forced link, which the fourth 1.6.3 build read as 'determined'; ``_anchored`` counts
    a held part only once the valve's other port's part is anchored. The point keeps its one
    head."""
    net = _psv_loop()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        LIMIT,
        [("CO", 0.0)],
    )
    at = _alone(net, LIMIT)
    assert at.reason is None, at.message
    assert at.head is not None
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    duty = state.pump_results["PU"]
    assert duty.operating_flow == pytest.approx(LIMIT, rel=1e-9)
    assert duty.operating_head == pytest.approx(15.0, rel=1e-6)
    assert duty.operating_head < at.head
    check = group_system_curve(net, ["PU"]).system_duty_check
    assert check is not None
    assert not check.agrees
    assert "vertical part" not in check.message


def test_the_case_s_own_duty_below_the_foot_keeps_the_duty_s_point_one_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backstop for what ``_lower_may_hold`` cannot see: a pump group's duty point is solved
    warm from the case's own solve, a steady state at that flow, so where the case's rise lies
    below the foot by more than D6's allowance the duty's point keeps its one head
    (``known``). With ``_lower_may_hold`` disabled, ``_two_floating``'s limit point on
    /system-curve becomes the one-sided vertical of the second 1.6.3 build, while the group's
    duty point at the same flow keeps its head, so the check still says the station alone sets
    the level there."""
    monkeypatch.setattr(sc, "_lower_may_hold", lambda *args: False)
    net = _two_floating()
    _assert_vertical(_alone(net, LIMIT), ("CO",), _two_floating_head())
    group = group_system_curve(net, ["PU"])
    [point] = [p for p in group.system_points if p.is_duty]
    assert point.reason is None, point.message
    assert point.head == pytest.approx(_two_floating_head(), rel=1e-5)
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert "the station alone sets the level there" in check.message
    assert "vertical part" not in check.message


def _double_check() -> Project:
    """``_standby`` with a double check valve (a backflow preventer) in V1's place: R0 (20 m) ->
    L0 -> check valve CVa -> Lm (1 m) -> check valve CVb -> L3 -> T1's branch."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        valve("CVa", "check"),
        valve("CVb", "check"),
        assigned_flow("D1", FLOOR_DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("CVa", "inlet"), length=10.0),
        connection("Lm", ("CVa", "outlet"), ("CVb", "inlet"), length=1.0),
        connection("L3", ("CVb", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    return project(comps, conns)


def test_a_double_check_valve_standby_is_a_vertical() -> None:
    """Both checks pass nothing at D1's flow, and ``flow_limit``'s cut is one of them. Closing
    the other leaves a part of the pump's side bounded only by an element passing nothing
    (``_lower_may_hold``'s trial). But a lower head would move T1 down, and with it the pocket
    behind the cut's check. That raises the head across the closed one, inlet to outlet, so it
    would pass flow from R0: it reopens, and T1 is held. Only heads at or above the open head,
    2 h(0.02, 10 m) (T1 at R0's 20 m, the standby pipes carrying nothing), hold, as with one
    check valve. The test that closed every such element without asking which way the part moved
    (the third 1.6.3 build) kept the one head here, SC-3's 39.8 m picture."""
    net = _double_check()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    [name] = at.reason.component_ids if at.reason else ("",)
    assert name in ("CVa", "CVb"), at.message
    _assert_vertical(at, (name,), _open_head())
    group = group_system_curve(net, ["PU"])
    check = group.system_duty_check
    assert check is not None
    assert check.agrees, check.message


STANDBY_PUMP_CURVE = [(0.0, 15.0), (0.01, 14.0), (0.02, 11.0), (0.03, 5.0)]
"""A standby pump's curve (test input): 15 m at shutoff."""


def _standby_pump() -> Project:
    """``_standby`` with a standby pump in V1's place and its discharge check valve: R0 (20 m) ->
    L0 -> PZ (STANDBY_PUMP_CURVE) -> LZ (2 m) -> check valve CV -> L3 -> T1's branch."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        {**pump("PZ"), "curveId": "C2"},
        valve("CV", "check"),
        assigned_flow("D1", FLOOR_DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("PZ", "suction"), length=10.0),
        connection("LZ", ("PZ", "discharge"), ("CV", "inlet"), length=2.0),
        connection("L3", ("CV", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    library = [
        {"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in CURVE]},
        {
            "id": "C2",
            "name": "C2",
            "points": [{"flow": q, "head": h} for q, h in STANDBY_PUMP_CURVE],
        },
    ]
    return make_project(comps, conns, pump_library=library)


def test_a_standby_pump_with_its_check_valve_is_a_vertical() -> None:
    """PZ and CV pass nothing at D1's flow. With PZ open at zero flow, at its 15 m shutoff (its
    pipes carry nothing), T1 is at R0's 20 m plus 15 m, so the open head is 15 + 2 h(0.02, 10 m).
    A lower head would move T1 down. Whichever of PZ and CV is outside the cut would then pass
    flow: CV, as for a double check, or PZ, its gain falling below its shutoff. So it reopens
    and only heads at or above that one hold."""
    net = _standby_pump()
    [at] = system_curve(net, "PU").limit_points
    assert at.flow == LIMIT
    [name] = at.reason.component_ids if at.reason else ("",)
    assert name in ("PZ", "CV"), at.message
    _assert_vertical(at, (name,), 15.0 + _open_head())
    check = group_system_curve(net, ["PU"]).system_duty_check
    assert check is not None
    assert check.agrees, check.message


def test_the_known_rise_refuses_above_its_bound_and_keeps_it_at_it() -> None:
    """``known`` is a rise a steady state at this flow has and D6's allowance there. A point is
    no vertical where the rise is below its head by more than the allowance; at it, it is. That
    is the duty check's own test, written the same way (``_on_vertical``: it agrees on a 'lower'
    vertical when the duty's rise >= openHead − the allowance), so the two agree to the last bit.
    On ``_standby`` with a check valve, at the limit."""
    net = _standby(valve("V1", "check"))
    built = build_network(net, fluid_properties(net.fluid))
    options = net.settings.solver_options
    forced = pump_forced(built, "PU")
    outer = run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=forced.pumps(LIMIT),
        forced_links=forced.links(LIMIT),
    )
    assert outer.converged, outer.message
    limit = flow_limit(built, "PU")
    head = _open_head()
    allowance = 0.01
    at = sc._closed_at_limit(built, outer, forced, limit, head, (head - allowance, allowance))
    assert at is not None
    assert at[1].open_head == head
    assert sc._closed_at_limit(built, outer, forced, limit, head, None) is not None
    below = math.nextafter(head - allowance, -math.inf)
    assert sc._closed_at_limit(built, outer, forced, limit, head, (below, allowance)) is None


def _pocket() -> Project:
    """The skeptics' second review's pocket: R1 (15 m) -> L1 (5 m) -> PU -> L2 (5 m) -> T1;
    T1's branch -> L3 -> PRV PR (outlet at T1's side, 168 kPa); PR's inlet -> L5 -> relief valve
    RV (248 kPa) -> L6 (30 m) -> R2 (5 m); T1 -> L4 (30 m) -> D1 (0.01 m³/s); ideal tee, the
    pump on POCKET_CURVE. The pocket between PR and RV has no supply and drains nowhere below RV's
    set pressure: the limit is D1's flow (PR passes nothing into T1), and so is the floor (RV
    passes nothing back into the pocket)."""
    relief = {
        "type": "relief_valve",
        "id": "RV",
        "name": "RV",
        "elevation": 0.0,
        "setPressure": 248_000.0,
        "capacity": {"kind": "effective", "area": 2.0e-4},
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
    }
    comps = [
        reservoir("R1", level=15.0),
        pump(),
        tee("T1"),
        valve("PR", "prv", setpoint=168_000.0),
        relief,
        reservoir("R2", level=5.0),
        assigned_flow("D1", POCKET_DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=5.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=5.0),
        connection("L3", ("T1", "branch"), ("PR", "outlet"), length=10.0),
        connection("L5", ("PR", "inlet"), ("RV", "inlet"), length=10.0),
        connection("L6", ("RV", "outlet"), ("R2", "port_1"), length=30.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=30.0),
    ]
    library = [
        {"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in POCKET_CURVE]}
    ]
    return make_project(comps, conns, pump_library=library)


POCKET_DEMAND = 0.01
"""m³/s, test input: D1's flow in ``_pocket``, its flow limit and floor."""
POCKET_CURVE = [(0.0, 3.0), (POCKET_DEMAND, 1.0), (0.02, 0.5)]
"""A pump curve (test input) through 1 m at D1's flow: below the open head at the limit."""


def test_a_pocket_behind_the_cut_s_element_keeps_the_head() -> None:
    """At 0.01 m³/s PR, across the cut, is active at zero flow and holds T1 at its setting head,
    H = p_set/(ρg) − 15 + 2 h(0.01, 5 m). Closed, it lets T1 rise; but the pocket behind it is
    fixed by nothing (RV passes nothing at that level), so T1 can also fall, PR open at zero flow
    with the pocket following it: heads below hold too (the case's own duty, 1 m on
    POCKET_CURVE, is one). The floor is the limit, but its element RV has no port on the pump's
    side, so the second 1.6.3 build's floor test named nothing and drew the vertical one-sided.
    Now the point keeps its one head, and the group system duty check says the station alone
    sets the level there."""
    net = _pocket()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert limit.floor is not None
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        POCKET_DEMAND,
        [("PR", 0.0)],
    )
    assert (limit.floor.flow, [(c.component_id, cap) for c, cap in limit.floor.elements]) == (
        POCKET_DEMAND,
        [("RV", 0.0)],
    )
    open_head = _setting_head(168_000.0) - 15.0 + 2.0 * pipe_loss(POCKET_DEMAND, 5.0)
    at = _alone(net, POCKET_DEMAND)
    assert at.reason is None, at.message
    assert at.head == pytest.approx(open_head, rel=1e-5)
    group = group_system_curve(net, ["PU"])
    assert group.duty is not None
    assert group.duty.flow == pytest.approx(POCKET_DEMAND, rel=1e-9)
    assert group.duty.head == pytest.approx(1.0, rel=1e-6)
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert "the station alone sets the level there" in check.message
    assert "vertical part" not in check.message


# --------------------------------------------------------------------------- the marker


def test_the_reason_states_the_words_that_tell_the_two_cases_apart() -> None:
    """valve_at_switch holds a valve at its switch and the elements across a cut passing no flow
    at the limit, with the same data, so the web tells them apart by the message (loose-ends.md
    §2 SC-3): the published reason states each case's words, and every message of each case
    holds them (the switch's: ``test_system_curve_reasons.SWITCH``)."""
    schema = app.openapi()["components"]["schemas"]["SystemCurvePoint"]["properties"]["reason"]
    description = schema["description"]
    switch_words, limit_words = "could also hold it throttled", "at this flow, the flow limit, "
    floor_words, both_words = "at this flow, the floor, ", "at this flow, both the flow limit "
    assert f"'{switch_words}'" in description
    assert f"'is undetermined: {limit_words}'" in description
    # Since 1.6.7 (docs/proposals/solver-limits.md §6.2 B1-2…B1-4): the floor's mirror and the
    # two-sided case, each with its own words.
    assert f"'is undetermined: {floor_words}'" in description
    assert f"'is undetermined: {both_words}and its floor, '" in description
    assert switch_words in SWITCH
    assert limit_words not in SWITCH
    for message in (
        _closed("check valve 'V1'", 1.0),
        _closed("check valve 'CA' and check valve 'CB'", 1.0, plural=True),
        _at_setting("PRV 'V1'", 1.0, rules=PRV_RULE),
        _closed("check valve 'V1'", 1.0, w="station"),
    ):
        assert f" is undetermined: {limit_words}" in message
        assert switch_words not in message
        assert floor_words not in message
    floor = system_curve(_floor_only(), "PU").limit_points[0].message
    assert f" is undetermined: {floor_words}" in floor
    assert limit_words not in floor
    assert switch_words not in floor
    both = system_curve(_floor_at_the_limit(), "PU").limit_points[0].message
    assert f" is undetermined: {both_words}" in both
    assert floor_words not in both
    assert switch_words not in both


def _floor_only() -> Project:
    """``_standby`` with V1 a check valve feeding R0 (15 m) from T1, an overflow: the pump must
    pass at least D1's flow (V1 keeps R0 from feeding T1), and nothing bounds it above."""
    net = _standby(valve("V1", "check"))
    data = net.model_dump(by_alias=True, mode="json")
    for conn in data["connections"]:
        if conn["id"] == "L0":
            conn["toComponentId"], conn["toPortId"] = "V1", "outlet"
        elif conn["id"] == "L3":
            conn["fromComponentId"], conn["fromPortId"] = "V1", "inlet"
    for comp in data["components"]:
        if comp["id"] == "R0":
            comp["liquidLevel"] = 15.0
    return Project.model_validate(data)
