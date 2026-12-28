"""The system curve's move engine (docs/proposals/solver-limits.md §6.1, B2-2…B2-5; CLAUDE.md
D10: a claim must be shown).

A point at the flow limit whose cut passes no flow (``_closed_at_limit``), or a control valve at
its switch (``_switch_message``), claims a vertical, every head on one side of its own holding,
only where the pressure the cut (or the valve held active) frees can move any distance with no
element changing its status (``_moves_freely``). The engine takes every one-way element at zero
flow as a constraint, not a join; moves only the pump parts freed, one at a time; drags a pocket
along where an element would change for it; lets an open PRV (PSV) passing flow inside a rising
(falling) part turn active at a bridge, its held side staying put once everything has been shown
to move up to its setting; and refuses only where an anchored part, the other pump part or the
moving part bounds the move. ``_lower_may_hold`` leaves a pocket put unless an element at its
switch drags it, restores a PRV (PSV) held at zero flow against an anchored side, reopens relief
valves (their rule is the check valve's, relative), and starts the cut's elements closed.
``_close_cut`` decides with ``_anchored``. A guarded switch keeps its head
(``KeptSwitch``), and a pump group's duty that holds above it is evidence of the segment.

Each new vertical asserts the open head in closed form and is pinned by /solve with the pump on a
steep curve through the limit flow: 1 m below the foot no steady state carries the flow, 100 m
above it one does. Each refusal of a segment is pinned where only the segment holds; the
conservative refusals (a closed PRV with a forward head in the moving part, the move budget)
are pinned holding, true verticals lost. The networks are the
design's and its review's (scratch layouts, copied here), every pipe the helpers' 0.1 m pipe,
every tee ideal but the Crane tee of the Crane-tee tests, every valve ideal (no resistance
given, no loss fully open), at z = 0. The heads are closed forms written out here: the
Darcy–Weisbach losses of the helpers' pipes (``test_system_curve_reasons.pipe_loss``, f from
``fluids.friction.Colebrook``) plus reservoir levels, a PRV's (PSV's) held head p_set/(ρg) plus
the velocity head of its outlet (inlet) pipe, and a Crane tee's branch K at no branch flow
(``fluids.fittings``) times the run's velocity head; a pipe carrying no flow, an element open
at zero flow and an ideal tee lose nothing, a pump open at zero flow gives its shutoff head, a
relief valve at zero flow loses its set pressure's head Δp_s/(ρg) (CLAUDE.md D23: h(0) =
h_set), and a reservoir without fittings has no entrance or exit loss (D10). The other numbers
are test inputs.
"""

import importlib
import itertools
import math
import time
from typing import Any, Literal

import pytest
from fluids.fittings import K_branch_converging_Crane, K_branch_diverging_Crane

from opensolve_pipe.models.api import SolveOptions
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project, system_curve
from opensolve_pipe.services.solver.budget import Budget, SolveCancelledError, use_budget
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.system_curve import MOVE_CHECKS, KeptSwitch, flow_limit

from .helpers import assigned_flow, connection, make_project, plug, reservoir, tee
from .test_system_curve_closed_at_limit import _assert_vertical, _closed
from .test_system_curve_limit_points import _alone
from .test_system_curve_reasons import CURVE, DENSITY, G, pipe_loss, pump, valve

sc_module = importlib.import_module("opensolve_pipe.services.solver.system_curve")

Q = 0.02
"""m³/s: the flow limit of the standby networks here (D1's demand, or S1's supply; test input)."""
WATER_998_2 = 998.2 * G
"""N/m³: ρg of water at 998.2 kg/m³, a test input setting the design's PRV and relief valve to
30 m of it (30.0060 m of the helpers' 998 kg/m³ fluid)."""
STANDBY_CURVE = [(0.0, 15.0), (0.01, 14.0), (0.02, 11.0), (0.03, 5.0)]
"""A standby pump's curve (test input): 15 m at shutoff."""


def h(q: float, length: float = 10.0) -> float:
    """The loss of a helpers' pipe of ``length`` at flow q, m."""
    return pipe_loss(q, length)


def velocity_head(q: float) -> float:
    """v²/(2g) in a helpers' 0.1 m pipe at flow q, m."""
    v = q / (math.pi * 0.1 * 0.1 / 4.0)
    return v * v / (2.0 * G)


def _library(*curves: tuple[str, list[tuple[float, float]]]) -> list[dict[str, Any]]:
    return [
        {"id": cid, "name": cid, "points": [{"flow": q, "head": hd} for q, hd in points]}
        for cid, points in curves
    ]


def _net(
    comps: list[dict[str, Any]],
    conns: list[dict[str, Any]],
    *curves: tuple[str, list[tuple[float, float]]],
) -> Project:
    return make_project(comps, conns, pump_library=_library(("C1", CURVE), *curves))


def _holds(net: Project, q: float, head: float, pump_id: str = "PU") -> bool:
    """Whether /solve runs ``pump_id`` at q with its curve a steep one through (q, head) (test
    input: 2000 m per m³/s, falling to half the head at q + head/4000): a pin of one head across
    the pump at that flow. Where only heads at or above a vertical's foot hold at q, a pin above
    the foot holds q, and one below it does not (the pump runs at another flow, or the solve
    finds no steady state)."""
    data = net.model_dump(by_alias=True, mode="json")
    steep = [(0.0, head + 2000.0 * q), (q, head), (q + 0.5 * head / 2000.0, 0.5 * head)]
    data["pumpLibrary"] = [*data["pumpLibrary"], *_library(("PIN", steep))]
    for comp in data["components"]:
        if comp["id"] == pump_id:
            comp["curveId"] = "PIN"
    state = solve_project(Project.model_validate(data), SolveOptions(include_system_curve=False))
    return state.converged and abs(state.pump_results[pump_id].operating_flow - q) <= 1.0e-6


def _pinned_vertical(net: Project, q: float, foot: float) -> None:
    """The /solve pins of a new vertical whose foot is ``foot`` at flow q."""
    assert not _holds(net, q, foot - 1.0), "1 m below the foot holds"
    assert _holds(net, q, foot + 100.0), "100 m above the foot does not hold"


def _limit_point(net: Project) -> Any:
    [at] = system_curve(net, "PU").limit_points
    return at


# --------------------------------------------------------------------------- B2-2: pockets


def _dead_zone() -> Project:
    """The review's dead zone: R1 (20 m) -> L1 -> PU -> L2 -> T1; R0 (20 m) -> L0 -> check valve
    V1 -> L3 -> T1's branch; T1 -> L4 -> T2 -> L6 -> D1 (Q); T2's branch -> L7 -> PRV VZ (set to
    40 m, above T2) -> L8 -> plug P1. VZ is open at zero flow, a dead end behind it."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        reservoir("R0", level=20.0),
        valve("V1", "check"),
        valve("VZ", "prv", setpoint=40.0 * DENSITY * G),
        plug("P1"),
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L7", ("T2", "branch"), ("VZ", "inlet"), length=10.0),
        connection("L8", ("VZ", "outlet"), ("P1", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def test_a_dead_end_behind_an_open_prv_moves_with_the_part_it_hangs_on() -> None:
    """At Q, V1 passes nothing (the cut), open at zero flow: T1 at R0's 20 m, so the open head is
    (20 + h(Q, L2)) − (20 − h(Q, L1)) = 2 h(Q, 10 m). Closed, V1 lets T1 rise. VZ, open at zero
    flow, joins the dead end behind it to T2: as a constraint, not a join, it is closed with no
    margin, and the dead end follows T2 up (a closed PRV with equal heads on both sides stays
    closed), so every higher head holds. On 1.6.6 the dead end counted as fixed, VZ 'opened', and
    the point kept its one head (the review's dead-zone test-first)."""
    net = _dead_zone()
    foot = 2.0 * h(Q)
    at = _limit_point(net)
    assert at.flow == Q
    _assert_vertical(at, ("V1",), foot)
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    _pinned_vertical(net, Q, foot)


# The template network of the fourth review's generator, seed 1125, copied (test inputs).
P_PS12, P_PR16 = 437_871.7286877146, 352_977.63983957394
"""Pa: the template's PSV and PRV settings, as its generator drew them."""


def _template_1125() -> Project:
    """S1 (supply 0.01 m³/s) -> L2 (30 m) -> check valve CH1 -> L4 (30 m) -> T3; T3's branch ->
    L6 (30 m) -> overflow check valve CH5 -> L8 (30 m) -> R7 (10 m); T3 -> L10 (5 m) -> T9 -> L11
    (10 m) -> PU; T9's branch -> L23 (30 m) -> plug P22; PU -> L13 (30 m) -> PSV PS12 -> L15
    (30 m) -> T14 -> L17 (10 m) -> PRV PR16 -> L19 (10 m) -> T18 -> L21 (10 m) -> D20
    (0.02 m³/s); T18's branch -> L25 (10 m) -> check valve CH24 -> L27 (30 m) -> R26 (10 m); R30
    (5 m) -> L31 (10 m) -> check valve CH28 -> L29 (5 m) -> T14's branch."""
    comps = [
        pump(),
        assigned_flow("S1", -0.01),
        valve("CH1", "check"),
        tee("T3"),
        valve("CH5", "check"),
        reservoir("R7", level=10.0),
        tee("T9"),
        valve("PS12", "psv", setpoint=P_PS12),
        tee("T14"),
        valve("PR16", "prv", setpoint=P_PR16),
        tee("T18"),
        assigned_flow("D20", 0.02),
        plug("P22"),
        valve("CH24", "check"),
        reservoir("R26", level=10.0),
        valve("CH28", "check"),
        reservoir("R30", level=5.0),
    ]
    conns = [
        connection("L2", ("S1", "port_1"), ("CH1", "inlet"), length=30.0),
        connection("L4", ("CH1", "outlet"), ("T3", "run_inlet"), length=30.0),
        connection("L6", ("T3", "branch"), ("CH5", "inlet"), length=30.0),
        connection("L8", ("CH5", "outlet"), ("R7", "port_1"), length=30.0),
        connection("L10", ("T3", "run_outlet"), ("T9", "run_inlet"), length=5.0),
        connection("L11", ("T9", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L13", ("PU", "discharge"), ("PS12", "inlet"), length=30.0),
        connection("L15", ("PS12", "outlet"), ("T14", "run_inlet"), length=30.0),
        connection("L17", ("T14", "run_outlet"), ("PR16", "inlet"), length=10.0),
        connection("L19", ("PR16", "outlet"), ("T18", "run_inlet"), length=10.0),
        connection("L21", ("T18", "run_outlet"), ("D20", "port_1"), length=10.0),
        connection("L23", ("T9", "branch"), ("P22", "port_1"), length=30.0),
        connection("L25", ("T18", "branch"), ("CH24", "inlet"), length=10.0),
        connection("L27", ("CH24", "outlet"), ("R26", "port_1"), length=30.0),
        connection("L29", ("T14", "branch"), ("CH28", "outlet"), length=5.0),
        connection("L31", ("CH28", "inlet"), ("R30", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def test_a_template_s_overflow_check_on_the_suction_side_is_a_vertical() -> None:
    """The pump passes at most S1's 0.01 m³/s (CH5 passes nothing back into T3): at that limit
    CH5 is open at zero flow, T3 at R7's 10 m, and PS12 holds its inlet at its setting, so the
    open head is (p_set/(ρg) + v²/2g(0.01) + h(0.01, 30 m)) − (10 − h(0.01, 5 m) − h(0.01,
    10 m)). The discharge's side is held (PS12 holds its inlet against T14, which R30 feeds
    through CH28 with D20's other 0.01 m³/s). Closed, CH5 lets the suction's part, fed by S1
    alone, fall, its dead end behind T9 with it, and nothing changes its status, so every higher
    head holds; on 1.6.6 the point kept its one head (the template sweep's seed 1125)."""
    net = _template_1125()
    built = build_network(net, fluid_properties(net.fluid))
    limit = flow_limit(built, "PU")
    assert (limit.flow, [(c.component_id, cap) for c, cap in limit.elements]) == (
        pytest.approx(0.01, rel=1e-12),
        [("CH5", 0.0)],
    )
    suction = 10.0 - h(0.01, 5.0) - h(0.01, 10.0)  # T3 at R7's level, then L10 and L11
    foot = P_PS12 / (DENSITY * G) + velocity_head(0.01) + h(0.01, 30.0) - suction
    at = _limit_point(net)
    _assert_vertical(at, ("CH5",), foot)
    assert at.message == _closed("check valve 'CH5'", at.reason.open_head)
    _pinned_vertical(net, 0.01, foot)


# --------------------------------------------------------------------------- B2-3: the layouts


def _frame(
    standby_comps: list[dict[str, Any]],
    standby_conns: list[dict[str, Any]],
    r0: float = 20.0,
    *curves: tuple[str, list[tuple[float, float]]],
) -> Project:
    """R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> D1 (Q), a standby way from R0 (``r0``) into
    T1's branch."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=r0),
        *standby_comps,
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
        *standby_conns,
    ]
    return _net(comps, conns, *curves)


def _prv_then_check() -> Project:
    """R0 (50 m) -> L0 -> PRV PR (30 m of 998.2 kg/m³ water) -> Lm (2 m) -> check valve CV ->
    L3 -> T1."""
    return _frame(
        [valve("PR", "prv", setpoint=30.0 * WATER_998_2), valve("CV", "check")],
        [
            connection("L0", ("R0", "port_1"), ("PR", "inlet"), length=10.0),
            connection("Lm", ("PR", "outlet"), ("CV", "inlet"), length=2.0),
            connection("L3", ("CV", "outlet"), ("T1", "branch"), length=10.0),
        ],
        50.0,
    )


def _foot_pump_check() -> Project:
    """R0 (20 m) -> L0 -> foot check valve CF -> Lf (2 m) -> standby pump PZ (STANDBY_CURVE) ->
    LZ (2 m) -> check valve CV -> L3 -> T1."""
    return _frame(
        [valve("CF", "check"), {**pump("PZ"), "curveId": "C2"}, valve("CV", "check")],
        [
            connection("L0", ("R0", "port_1"), ("CF", "inlet"), length=10.0),
            connection("Lf", ("CF", "outlet"), ("PZ", "suction"), length=2.0),
            connection("LZ", ("PZ", "discharge"), ("CV", "inlet"), length=2.0),
            connection("L3", ("CV", "outlet"), ("T1", "branch"), length=10.0),
        ],
        20.0,
        ("C2", STANDBY_CURVE),
    )


def _triple_check() -> Project:
    """R0 (20 m) -> L0 -> check valves CA, CB and CC on 1 m spools (La, Lb) -> L3 -> T1."""
    return _frame(
        [valve("CA", "check"), valve("CB", "check"), valve("CC", "check")],
        [
            connection("L0", ("R0", "port_1"), ("CA", "inlet"), length=10.0),
            connection("La", ("CA", "outlet"), ("CB", "inlet"), length=1.0),
            connection("Lb", ("CB", "outlet"), ("CC", "inlet"), length=1.0),
            connection("L3", ("CC", "outlet"), ("T1", "branch"), length=10.0),
        ],
    )


def _prv_double_check() -> Project:
    """R0 (50 m) -> L0 -> PRV PR (30 m of 998.2 kg/m³ water) -> Lm (2 m) -> check valves CA and
    CB on a 1 m spool (La) -> L3 -> T1."""
    return _frame(
        [
            valve("PR", "prv", setpoint=30.0 * WATER_998_2),
            valve("CA", "check"),
            valve("CB", "check"),
        ],
        [
            connection("L0", ("R0", "port_1"), ("PR", "inlet"), length=10.0),
            connection("Lm", ("PR", "outlet"), ("CA", "inlet"), length=2.0),
            connection("La", ("CA", "outlet"), ("CB", "inlet"), length=1.0),
            connection("L3", ("CB", "outlet"), ("T1", "branch"), length=10.0),
        ],
        50.0,
    )


def _one_part() -> Project:
    """A duty pump PU and a standby PU2 (both on CURVE, 45 m shutoff) between the same headers:
    S1 (supply Q) -> L1 -> TS; TS -> L2 -> PU -> L5 -> TD; TS's branch -> L3 -> PU2 -> L4 -> TD's
    branch; TD -> L6 -> T2 -> L7 -> D1 (Q); T2's branch -> L8 -> PSV PS's outlet; PS's inlet ->
    L9 -> check valve CK's inlet; CK -> L10 -> R (20 m). The discharge's level is held only
    through PS and CK, which pass nothing either way."""
    comps = [
        assigned_flow("S1", -Q),
        tee("TS"),
        pump(),
        pump("PU2"),
        tee("TD"),
        tee("T2"),
        assigned_flow("D1", Q),
        reservoir("R", level=20.0),
        valve("PS", "psv", setpoint=185_308.0),
        valve("CK", "check"),
    ]
    conns = [
        connection("L1", ("S1", "port_1"), ("TS", "run_inlet"), length=10.0),
        connection("L2", ("TS", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L3", ("TS", "branch"), ("PU2", "suction"), length=10.0),
        connection("L4", ("PU2", "discharge"), ("TD", "branch"), length=10.0),
        connection("L5", ("PU", "discharge"), ("TD", "run_inlet"), length=10.0),
        connection("L6", ("TD", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L7", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L8", ("T2", "branch"), ("PS", "outlet"), length=10.0),
        connection("L9", ("PS", "inlet"), ("CK", "inlet"), length=10.0),
        connection("L10", ("CK", "outlet"), ("R", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def _prv_feet() -> float:
    """T1 at the PRV's held head (zero flow in Lm and L3): 30 m of 998.2 kg/m³ water in the
    helpers' fluid, so the open head is 30 × 998.2/998 + 2 h(Q, 10 m) − 20."""
    return 30.0 * WATER_998_2 / (DENSITY * G) + 2.0 * h(Q) - 20.0


LAYOUTS: dict[str, tuple[Any, tuple[str, ...], Any]] = {
    # name: (network, the elements named, the open head in closed form)
    "prv_then_check": (_prv_then_check, ("CV",), _prv_feet),
    # PZ open at zero flow gives its 15 m shutoff: T1 at 20 + 15 m
    "foot_pump_check": (_foot_pump_check, ("CV",), lambda: 35.0 + 2.0 * h(Q) - 20.0),
    "triple_check": (_triple_check, ("CC",), lambda: 2.0 * h(Q)),
    "prv_double_check": (_prv_double_check, ("CB",), _prv_feet),
    # PU2 open at zero flow, at its 45 m shutoff, joins TS to TD: H = 45 + h(Q, L2) + h(Q, L5)
    "one_part": (_one_part, ("PS", "PU2"), lambda: 45.0 + 2.0 * h(Q)),
}


@pytest.mark.parametrize("name", list(LAYOUTS))
def test_the_five_standby_layouts_are_verticals(name: str) -> None:
    """``_lower_may_hold``'s five refusals (the design's B2-3 layouts): each standby passes
    nothing at Q, and every head below the open one has an element reopen against an anchored
    side, or the PRV held at zero flow restored to its setting. 1.6.6 kept one head each:
    - a PRV held at its setting outside the cut was closed and never restored (prv_then_check,
      prv_double_check: 11.2069 m, 30.0060 + 2 h(Q) − 20);
    - an element touching a pocket was never reopened (foot_pump_check, 16.2009 m: 35 + 2 h(Q)
      − 20; triple_check, 1.2009 m: 2 h(Q));
    - the cut's elements held open joined the standby pump's ports to the duty's, one part, and
      the test refused before any move (one_part, 46.2009 m: 45 + 2 h(Q)).
    Each is now 'lower', the cut's elements starting closed and reopening only where the move
    forces them, and is pinned by /solve."""
    build, ids, foot_of = LAYOUTS[name]
    net = build()
    foot = foot_of()
    at = _limit_point(net)
    assert at.flow == Q
    _assert_vertical(at, ids, foot)
    _pinned_vertical(net, Q, foot)


def test_the_one_part_layout_names_both_elements_in_its_words() -> None:
    """The words of the two-element cut: the PSV and the standby pump pass no flow, open at zero
    flow, and closed hold any higher head."""
    at = _limit_point(_one_part())
    assert at.reason is not None
    assert at.message == _closed(
        "PSV 'PS' and pump 'PU2'",
        at.reason.open_head,
        rules=(
            "a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall "
            "below its setting; a pump passes no reverse flow, nor any flow against more than its "
            "shutoff head"
        ),
        plural=True,
    )


RELIEF_SET = 30.0 * WATER_998_2
"""Pa: the relief valve's set pressure (test input), 30.0060 m of the helpers' fluid."""


def _relief_check() -> Project:
    """The review's relief check: R0 (50 m) -> L0 -> relief valve RV (RELIEF_SET) -> Lm (2 m) ->
    check valve CV -> L3 -> T1."""
    relief = {
        "type": "relief_valve",
        "id": "RV",
        "name": "RV",
        "elevation": 0.0,
        "setPressure": RELIEF_SET,
        "capacity": {"kind": "effective", "area": 2.0e-4},
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
    }
    return _frame(
        [relief, valve("CV", "check")],
        [
            connection("L0", ("R0", "port_1"), ("RV", "inlet"), length=10.0),
            connection("Lm", ("RV", "outlet"), ("CV", "inlet"), length=2.0),
            connection("L3", ("CV", "outlet"), ("T1", "branch"), length=10.0),
        ],
        50.0,
    )


def test_a_relief_valve_open_at_its_set_difference_reopens_against_a_lower_head() -> None:
    """At Q, RV is open at zero flow, losing exactly its set pressure's head (D23: h(0) = h_set =
    Δp_s/(ρg)), so T1 is at 50 − Δp_s/(ρg) and the open head is 50 − Δp_s/(ρg) + 2 h(Q) − 20 =
    1.19490 m. A lower head would move T1 down, raising the difference across RV above its set:
    it reopens, as a check valve does, its rule being the check valve's with h_set as the
    cracking head (relative, not an absolute pressure, as ``_REOPENING``'s docstring said of it
    on 1.6.6). So only heads at or above the open one hold: a vertical, where 1.6.6 left relief
    valves closed in ``_lower_may_hold``'s trial and kept the one head 1.19490 m (the review's
    fail-first test for the relief addition)."""
    net = _relief_check()
    foot = 50.0 - RELIEF_SET / (DENSITY * G) + 2.0 * h(Q) - 20.0
    at = _limit_point(net)
    _assert_vertical(at, ("CV",), foot)
    assert at.message == _closed("check valve 'CV'", at.reason.open_head)
    _pinned_vertical(net, Q, foot)


# --------------------------------------------------------------------------- B2-3: Crane tees


def _crane_standby(checks: tuple[str, ...], r1: float = 20.0) -> Project:
    """``_frame`` with T1 a Crane tee (a tee's default loss model, TSD §5.4) and R1 at ``r1``:
    R0 (20 m) -> L0 -> the check valves ``checks`` on 1 m spools -> L3 -> T1's branch."""
    comps = [
        reservoir("R1", level=r1),
        pump(),
        tee("T1", loss_model="crane"),
        reservoir("R0", level=20.0),
        *[valve(c, "check") for c in checks],
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L0", ("R0", "port_1"), (checks[0], "inlet"), length=10.0),
        *[
            connection(f"L{a}", (a, "outlet"), (b, "inlet"), length=1.0)
            for a, b in itertools.pairwise(checks)
        ],
        connection("L3", (checks[-1], "outlet"), ("T1", "branch"), length=10.0),
    ]
    return _net(comps, conns)


def _crane_head_and_band(r1: float) -> tuple[float, float]:
    """The head across PU as solved at Q in ``_crane_standby``, and how far below it heads hold
    too, both in closed form. T1's branch carries no flow and lies at R0's 20 m (the check valves
    open at zero flow, L0 and L3 carrying nothing), and T1 holds that leg at zero flow while the
    branch port lies between its zero-flow limits (``status._dead_band``, TSD §5.4): the run's
    EGL − K_d v²/(2g), flow just out through the branch (diverging), and + K_c v²/(2g), flow just
    in (converging), K_d = K_branch_diverging_Crane and K_c = K_branch_converging_Crane at no
    branch flow (fluids: 1.0 and −0.9 here; the run's K is 0 there), v the run's velocity at Q.
    The solve has the branch at the diverging limit, so the head is 20 − r1 + K_d v²/(2g)
    + 2 h(Q) (L1 and L2), and the line may fall (K_d + K_c) v²/(2g), 0.0331 m, with the standby
    closed and the leg held."""
    k_d = K_branch_diverging_Crane(0.1, 0.1, Q, 0.0, 90.0)
    k_c = K_branch_converging_Crane(0.1, 0.1, Q, 0.0, 90.0)
    return 20.0 - r1 + k_d * velocity_head(Q) + 2.0 * h(Q), (k_d + k_c) * velocity_head(Q)


def _d6(head: float) -> float:
    """D6's allowance on a head, m: 0.5 % or 0.01 m, whichever is looser (CLAUDE.md D6)."""
    return max(0.005 * abs(head), 0.01)


@pytest.mark.parametrize("checks", [("CA",), ("CA", "CB", "CC")])
def test_a_standby_through_a_crane_tee_keeps_its_head_where_its_band_passes_d6(
    checks: tuple[str, ...],
) -> None:
    """The adversarial review's BE-ADV-2: T1's branch leg at zero flow is no join for a lower
    head. The line may fall by T1's zero-flow band, 0.0331 m, with the leg held and the standby
    closed (/solve holds Q half the band below the head as solved), more than D6 allows there
    (0.01 m of 1.5315 m), so no vertical from that head is claimed and the point keeps it.
    ``_lower_may_hold`` took the leg as a join, reopened the check valves against R0 and claimed
    'lower' at 1.5315 m: with one check valve on 1.6.6 too, and with three once B-engine dragged
    the pockets between them."""
    net = _crane_standby(checks)
    head, band = _crane_head_and_band(20.0)
    assert band > _d6(head)  # the case's premise
    at = _limit_point(net)
    assert at.reason is None, at.message
    assert (at.flow, at.converged) == (Q, True)
    assert at.head == pytest.approx(head, rel=1e-5)
    assert _holds(net, Q, head - 0.5 * band), "a head inside the band below does not hold"
    assert not _holds(net, Q, head - 1.0), "1 m below holds"
    assert _holds(net, Q, head + 100.0), "100 m above does not hold"


@pytest.mark.parametrize("checks", [("CA",), ("CA", "CB", "CC")])
def test_a_standby_through_a_crane_tee_is_a_vertical_where_its_band_lies_within_d6(
    checks: tuple[str, ...],
) -> None:
    """A guard for D6's allowance: with R1 at 10 m (test input) the head as solved is 11.5315 m,
    and T1's band, 0.0331 m, lies within D6 of it (0.0577 m), the same answer (CLAUDE.md D13),
    so the leg is taken as a join and the vertical from that head stands, as with an ideal tee."""
    net = _crane_standby(checks, r1=10.0)
    head, band = _crane_head_and_band(10.0)
    assert band <= _d6(head)  # the case's premise
    at = _limit_point(net)
    assert at.flow == Q
    _assert_vertical(at, checks[-1:], head)
    assert _holds(net, Q, head - 0.5 * band)  # within D6 of the foot: the same answer
    _pinned_vertical(net, Q, head)


# --------------------------------------------------------------------------- B2-4: ORD2


def _ord2(prv_first: bool) -> Project:
    """The review's network ORD2: R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> T2 -> L6 -> D1 (Q);
    R0 (20 m) -> L0 -> check valve V1 -> L3 -> T1's branch; T2's branch -> L7 -> PRV PX (10 m)
    -> L8 -> T3, a pocket P; R0b (20 m) -> L9 -> check valve V2 -> L10 -> T3's branch; T3 -> L11
    -> T6; S_P (supply 0.01 m³/s) -> L12 -> T6's branch; T6 -> L13 -> PRV PR (10 m) -> L14 -> DQ
    (0.01 m³/s). PX is closed, its outlet above its setting; PR, active at its setting, passes
    S_P's supply to DQ. ``prv_first``: PR listed first among the components, else last."""
    pr = valve("PR", "prv", setpoint=10.0 * WATER_998_2)
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        tee("T3"),
        tee("T6"),
        reservoir("R0", level=20.0),
        reservoir("R0b", level=20.0),
        valve("V1", "check"),
        valve("V2", "check"),
        valve("PX", "prv", setpoint=10.0 * WATER_998_2),
        assigned_flow("D1", Q),
        assigned_flow("SP", -0.01),
        assigned_flow("DQ", 0.01),
    ]
    comps = [pr, *comps] if prv_first else [*comps, pr]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L7", ("T2", "branch"), ("PX", "inlet"), length=10.0),
        connection("L8", ("PX", "outlet"), ("T3", "run_inlet"), length=10.0),
        connection("L9", ("R0b", "port_1"), ("V2", "inlet"), length=10.0),
        connection("L10", ("V2", "outlet"), ("T3", "branch"), length=10.0),
        connection("L11", ("T3", "run_outlet"), ("T6", "run_inlet"), length=10.0),
        connection("L12", ("SP", "port_1"), ("T6", "branch"), length=10.0),
        connection("L13", ("T6", "run_outlet"), ("PR", "inlet"), length=10.0),
        connection("L14", ("PR", "outlet"), ("DQ", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


@pytest.mark.parametrize("prv_first", [True, False])
def test_the_closed_cut_is_decided_from_the_parts_in_either_component_order(
    prv_first: bool,
) -> None:
    """On 0 to 0.04 m³/s in 41 flows, 0.02 is the limit (the cut V1 and V2) and a grid flow. With
    the cut closed, T1's part and the pocket P each lose their fixed head. The inner solve's
    topology check, which ``_close_cut`` read on 1.6.6, stops at the first problem in link order:
    with PR listed before the pump it stopped at PR's part and did not list the forced link, and
    the point kept 1.2009 m; listed after, it gave the vertical. ``_anchored`` decides from the
    parts in either order: V1 open at zero flow, T1 at R0's 20 m, the open head 2 h(Q, 10 m), any
    higher head holding (T1 rises, PX stays closed, P stays put)."""
    net = _ord2(prv_first)
    curve = system_curve(net, "PU", flow_max=0.04, num_points=41)
    assert curve.limit_points == []
    at = curve.points[20]
    assert at.flow == pytest.approx(Q, rel=1e-12)
    foot = 2.0 * h(Q)
    _assert_vertical(at, ("V1",), foot)
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    _pinned_vertical(net, Q, foot)


# --------------------------------------------------------------------------- B2-5: the guard


P_VP = 300_000.0
"""Pa: the PRV that passes S3's supply in Q3 (test input), 30.64 m of the helpers' fluid."""


def _q3() -> Project:
    """The skeptics' network Q3: R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> FCV VF (0.03 m³/s)
    -> L5 -> R2 (20 m); S3 (supply 0.01 m³/s) -> L7 -> PRV VP (P_VP) -> L8 -> T1's branch. VF
    passes at most 0.03 m³/s and S3 supplies 0.01: the limit is 0.02 m³/s, at VF."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        valve("VF", "fcv", setpoint=0.03),
        reservoir("R2", level=20.0),
        assigned_flow("S3", -0.01),
        valve("VP", "prv", setpoint=P_VP),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("VF", "inlet"), length=10.0),
        connection("L5", ("VF", "outlet"), ("R2", "port_1"), length=10.0),
        connection("L7", ("S3", "port_1"), ("VP", "inlet"), length=10.0),
        connection("L8", ("VP", "outlet"), ("T1", "branch"), length=10.0),
    ]
    return _net(comps, conns)


def test_an_fcv_switch_whose_freed_pressure_a_prv_bounds_keeps_its_head() -> None:
    """At 0.02 m³/s VF passes its setpoint, at its switch: fully open, T1 = 20 + 2 h(0.03, 10 m)
    and the head 2 h(0.03, 10 m) + 2 h(0.02, 10 m). Throttled, VF lets T1 rise, but VP passes
    S3's supply into T1 only while its outlet, T1 + h(0.01, L8), is at or below its held head
    p_set/(ρg) + v²/2g(0.01): above, it turns active and holds T1 there. So only heads up to
    Δ_top = p_set/(ρg) + v²/2g(0.01) − 20 − 2 h(0.03) − h(0.01) ≈ 7.94 m above the open one hold
    (a segment), which no one-sided bound says. 1.1.0 to 1.6.6 claimed a vertical there (at the
    grid point; at the limit point from 1.6.2); the move engine refuses it (VP would turn active
    with the pump's own side held), and the point keeps its head, the limit point and the grid
    point at 0.02 alike, VF kept at its switch (``KeptSwitch``). Pinned: 2 m above the open head
    holds, 10 m above does not (8 m would sit 0.05 m past the top, the review's finding)."""
    net = _q3()
    head = 2.0 * h(0.03) + 2.0 * h(0.02)
    top = P_VP / (DENSITY * G) + velocity_head(0.01) - 20.0 - 2.0 * h(0.03) - h(0.01)
    assert 7.5 < top < 8.5
    at = _limit_point(net)
    assert at.flow == pytest.approx(0.02, rel=1e-12)
    grid = system_curve(net, "PU", flow_max=0.04, num_points=41).points[20]
    assert grid.flow == pytest.approx(0.02, rel=1e-12)
    for point in (at, grid):
        assert (point.reason, point.message, point.converged) == (None, "", True)
        assert point.head == pytest.approx(head, rel=1e-5)
        assert point.kept_switch == KeptSwitch("VF", "fcv", "above")
    assert _holds(net, 0.02, head + 2.0)
    assert not _holds(net, 0.02, head + 10.0)


def _q3_det(order: Literal["VPa,VP2", "VP2,VPa"]) -> Project:
    """The review's network Q3DET: R1 (20 m) -> L1 -> PU -> L2 -> PRV VPa (60 m of 998.2 kg/m³
    water, open, passing the flow) -> L3 -> T2 -> L4 -> FCV VF (0.03 m³/s) -> L5 -> R2 (20 m);
    S3 (supply 0.01 m³/s) -> L7 -> PRV VP2 (30 m of it) -> L8 -> T2's branch; the two PRVs listed
    in ``order``."""
    prvs = {
        "VPa": valve("VPa", "prv", setpoint=60.0 * WATER_998_2),
        "VP2": valve("VP2", "prv", setpoint=30.0 * WATER_998_2),
    }
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T2"),
        valve("VF", "fcv", setpoint=0.03),
        reservoir("R2", level=20.0),
        assigned_flow("S3", -0.01),
        *[prvs[k] for k in order.split(",")],
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("VPa", "inlet"), length=10.0),
        connection("L3", ("VPa", "outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L4", ("T2", "run_outlet"), ("VF", "inlet"), length=10.0),
        connection("L5", ("VF", "outlet"), ("R2", "port_1"), length=10.0),
        connection("L7", ("S3", "port_1"), ("VP2", "inlet"), length=10.0),
        connection("L8", ("VP2", "outlet"), ("T2", "branch"), length=10.0),
    ]
    return _net(comps, conns)


@pytest.mark.parametrize("order", ["VPa,VP2", "VP2,VPa"])
def test_an_fcv_switch_behind_an_open_prv_keeps_its_head_in_either_order(
    order: Literal["VPa,VP2", "VP2,VPa"],
) -> None:
    """Q3 with an open PRV VPa (60 m) between the pump and T2. As the discharge's part rises, T2
    reaches VP2's 30 m (VP2 then turns active and holds it) long before VPa reaches its 60 m:
    only a segment holds, Δ_top = 30 × 998.2/998 + v²/2g(0.01) − 20 − 2 h(0.03) − h(0.01) ≈
    7.3 m. The design's detach rule fixed VPa's held side at its own setting without checking
    the rest on the way up and kept the over-claim where VPa came first; the phase-1 check (the
    review's fix) refuses it in either order, the point keeping the head with VF and VPa fully
    open, 2 h(0.03, 10 m) + 3 h(0.02, 10 m) (1.6.6 claimed a vertical in both orders)."""
    net = _q3_det(order)
    head = 2.0 * h(0.03) + 3.0 * h(0.02)
    top = 30.0 * WATER_998_2 / (DENSITY * G) + velocity_head(0.01) - 20.0 - 2.0 * h(0.03)
    top -= h(0.01)
    assert 7.0 < top < 7.5
    at = _limit_point(net)
    assert (at.reason, at.message) == (None, "")
    assert at.head == pytest.approx(head, rel=1e-5)
    assert at.kept_switch == KeptSwitch("VF", "fcv", "above")
    assert _holds(net, 0.02, head + 2.0)
    assert not _holds(net, 0.02, head + 10.0)


def _det(order: Literal["VP,VP2", "VP2,VP"]) -> Project:
    """The review's network DET: R1 (20 m) -> L1 -> PU -> L2 -> T1; R0 (20 m) -> L0 -> check
    valve V1 -> L3 -> T1's branch; T1 -> L4 -> PRV VP (60 m of 998.2 kg/m³ water, open, passing
    the flow) -> L5 -> T2 -> L6 -> D1 (0.03 m³/s); S3 (supply 0.01 m³/s) -> L7 -> PRV VP2 (30 m
    of it) -> L8 -> T2's branch; the two PRVs listed in ``order``."""
    prvs = {
        "VP": valve("VP", "prv", setpoint=60.0 * WATER_998_2),
        "VP2": valve("VP2", "prv", setpoint=30.0 * WATER_998_2),
    }
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        reservoir("R0", level=20.0),
        valve("V1", "check"),
        *[prvs[k] for k in order.split(",")],
        assigned_flow("D1", 0.03),
        assigned_flow("S3", -0.01),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("VP", "inlet"), length=10.0),
        connection("L5", ("VP", "outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("L7", ("S3", "port_1"), ("VP2", "inlet"), length=10.0),
        connection("L8", ("VP2", "outlet"), ("T2", "branch"), length=10.0),
    ]
    return _net(comps, conns)


@pytest.mark.parametrize("order", ["VP,VP2", "VP2,VP"])
def test_two_open_prvs_in_series_bound_the_closed_cut_in_either_order(
    order: Literal["VP,VP2", "VP2,VP"],
) -> None:
    """A guard (it passes on 1.6.6, and failed on the design's prototype): at 0.02 m³/s V1, the
    cut, is open at zero flow, T1 at R0's 20 m, the head 2 h(0.02, 10 m). Closed, V1 lets T1
    rise, but T2 = T1 − h(0.02, L4) − h(0.02, L5) (VP open) reaches VP2's 30 m first, where VP2
    turns active and holds T2: only Δ_top = 30 × 998.2/998 + v²/2g(0.01) − 20 + 2 h(0.02) −
    h(0.01) ≈ 11.1 m holds. The prototype's detach rule let VP turn active at its 60 m and hold
    T2 without checking VP2 on the way, a false vertical where VP came first; with the phase-1
    check the point keeps its one head in either order, pinned at 5 m (holds) and 20 m (does
    not) above it."""
    net = _det(order)
    head = 2.0 * h(0.02)
    top = 30.0 * WATER_998_2 / (DENSITY * G) + velocity_head(0.01) - 20.0 + 2.0 * h(0.02)
    top -= h(0.01)
    assert 10.5 < top < 11.5
    at = _limit_point(net)
    assert (at.reason, at.message) == (None, "")
    assert at.head == pytest.approx(head, rel=1e-5)
    assert _holds(net, 0.02, head + 5.0)
    assert not _holds(net, 0.02, head + 20.0)


# --------------------------------------------------------------------------- B2-2: settings


def _standby_to(comps: list[dict[str, Any]], conns: list[dict[str, Any]]) -> Project:
    """R1 (20 m) -> L1 -> PU -> L2 -> T1, with a standby check valve V1 from R0 (20 m) into T1's
    branch (L0, L3), T1's run outlet feeding ``comps`` through ``conns``."""
    return _net(
        [
            reservoir("R1", level=20.0),
            pump(),
            tee("T1"),
            reservoir("R0", level=20.0),
            valve("V1", "check"),
            *comps,
        ],
        [
            connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
            connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
            connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
            connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
            *conns,
        ],
    )


def _prv_chain(far_first: bool) -> Project:
    """Three open PRVs in series between T1 and D1 (Q): T1 -> L4 -> PA (60 m of the helpers'
    fluid) -> La (1 m) -> PB (50 m) -> Lb (1 m) -> PC (40 m) -> L6 -> D1. ``far_first``: PC, PB
    and PA listed in that order, components and connections, else PA first."""
    prvs = [
        valve(v, "prv", setpoint=hd * DENSITY * G) for v, hd in (("PA", 60), ("PB", 50), ("PC", 40))
    ]
    conns = [
        connection("L4", ("T1", "run_outlet"), ("PA", "inlet"), length=10.0),
        connection("La", ("PA", "outlet"), ("PB", "inlet"), length=1.0),
        connection("Lb", ("PB", "outlet"), ("PC", "inlet"), length=1.0),
        connection("L6", ("PC", "outlet"), ("D1", "port_1"), length=10.0),
    ]
    if far_first:
        prvs, conns = prvs[::-1], conns[::-1]
    return _standby_to([*prvs, assigned_flow("D1", Q)], conns)


@pytest.mark.parametrize("far_first", [False, True])
def test_open_prvs_in_series_each_turn_active_on_the_way_up(far_first: bool) -> None:
    """At Q, V1 passes nothing (the cut), open at zero flow: T1 at R0's 20 m, the open head
    2 h(Q, 10 m), and PA, PB and PC open, passing Q, their outlets far below their settings.
    Closed, V1 lets T1 rise; each PRV's outlet rises with it until the PRV turns active at its
    setting and holds the side beyond it, while the rest rises on: every higher head holds. The
    engine lets an open PRV passing flow inside the rising part turn active at a bridge once
    everything still moving has been shown to move up to its setting (phase 1, which meets the
    other PRVs and lets each turn active in turn: nested), PA first however they are listed
    (``test_open_prvs_in_series_take_n_plus_one_moves_in_either_listed_order``). On 1.6.6 an
    open PRV in the rising part refused ('its outlet rises to its setting'), and the point kept
    its one head."""
    net = _prv_chain(far_first)
    foot = 2.0 * h(Q)
    at = _limit_point(net)
    _assert_vertical(at, ("V1",), foot)
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    _pinned_vertical(net, Q, foot)


def _prv_zones(k: int) -> Project:
    """k zones off one header, each through an open PRV: T1 -> H1 -> … -> H(k−1) (tees on 1 m
    spools), the i-th tee's branch -> Bi (1 m) -> PRV Zi ((40 + i) m of the helpers' fluid) -> Ei
    (1 m) -> Di (Q/k); the last zone off H(k−1)'s run outlet (T1's, where k is 1)."""
    comps: list[dict[str, Any]] = []
    conns: list[dict[str, Any]] = []
    feed = ("T1", "run_outlet")
    for i in range(1, k + 1):
        comps += [
            valve(f"Z{i}", "prv", setpoint=(40.0 + i) * DENSITY * G),
            assigned_flow(f"D{i}", Q / k),
        ]
        if i < k:
            comps.append(tee(f"H{i}"))
            conns += [
                connection(f"S{i}", feed, (f"H{i}", "run_inlet"), length=1.0),
                connection(f"B{i}", (f"H{i}", "branch"), (f"Z{i}", "inlet"), length=1.0),
            ]
            feed = (f"H{i}", "run_outlet")
        else:
            conns.append(connection(f"B{i}", feed, (f"Z{i}", "inlet"), length=1.0))
        conns.append(connection(f"E{i}", (f"Z{i}", "outlet"), (f"D{i}", "port_1"), length=1.0))
    return _standby_to(comps, conns)


def _counted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the moves the engine checks (``_drags_freely``'s calls, a phase-1 check one), and
    fail as soon as one test has checked more than ``MOVE_CHECKS``."""
    real = sc_module._drags_freely
    calls = [0]

    def counting(*args: Any, **kwargs: Any) -> bool:
        calls[0] += 1
        assert calls[0] <= MOVE_CHECKS, "more moves checked than MOVE_CHECKS"
        return bool(real(*args, **kwargs))

    monkeypatch.setattr(sc_module, "_drags_freely", counting)
    return calls


def test_prv_zones_off_one_header_turn_active_in_any_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three PRV zones off the header behind the standby: as T1 rises each zone's PRV may reach
    its setting before or after the others, and the engine checks each set of them that may
    have reached its setting, 2³ moves, which covers every order (3! of them): all hold, so
    every head from 2 h(Q, 10 m) up holds (on 1.6.6 an open PRV in the rising part
    refused, keeping one head)."""
    calls = _counted(monkeypatch)
    net = _prv_zones(3)
    foot = 2.0 * h(Q)
    at = _limit_point(net)
    _assert_vertical(at, ("V1",), foot)
    assert calls[0] == 2**3
    _pinned_vertical(net, Q, foot)


@pytest.mark.parametrize("k", [9, 24])
def test_the_engine_checks_at_most_move_checks_moves_and_then_keeps_the_head(
    k: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With k PRV zones the sets of them that may have reached their settings are 2^k, each a
    move the engine checks (12 zones took about 1.1 s, and 18 PRVs in series listed from the far
    end 48 s, before the budget). Past ``MOVE_CHECKS`` (2^8 = 256) the test refuses,
    conservatively, and the point keeps its head, 2 h(Q, 10 m), as on 1.6.6; the vertical is
    true (pinned 1 m below and 100 m above), a loss the refusal accepts. The budget bounds the
    moves; each move's cost and the request's time budget are
    ``test_one_move_checks_each_link_a_bounded_number_of_times`` and
    ``test_the_request_s_deadline_stops_the_move_engine``'s."""
    calls = _counted(monkeypatch)
    net = _prv_zones(k)
    at = _limit_point(net)
    assert (at.reason, at.message, at.converged) == (None, "", True)
    assert at.head == pytest.approx(2.0 * h(Q), rel=1e-5)
    assert calls[0] <= MOVE_CHECKS
    if k == 9:
        _pinned_vertical(net, Q, at.head)


# --------------------------------------------------------------------------- the review: cost


def _zones_and_pockets(k: int, n: int) -> Project:
    """The review's network costnet (BE-COST): ``_prv_zones(k)``'s zones fed from a tee TC
    (T1 -> LC (1 m) -> TC's run) and, off TC's branch, a dead end of n check valves K1 … Kn on
    1 m spools (C1 … Cn) closed by a plug PE (CE): at the limit each check valve passes nothing,
    so the n pockets between them are dragged along by every move that raises TC."""
    comps: list[dict[str, Any]] = [tee("TC")]
    conns = [connection("LC", ("T1", "run_outlet"), ("TC", "run_inlet"), length=1.0)]
    feed = ("TC", "run_outlet")
    for i in range(1, k + 1):
        comps += [
            valve(f"Z{i}", "prv", setpoint=(40.0 + i) * DENSITY * G),
            assigned_flow(f"D{i}", Q / k),
        ]
        if i < k:
            comps.append(tee(f"H{i}"))
            conns += [
                connection(f"S{i}", feed, (f"H{i}", "run_inlet"), length=1.0),
                connection(f"B{i}", (f"H{i}", "branch"), (f"Z{i}", "inlet"), length=1.0),
            ]
            feed = (f"H{i}", "run_outlet")
        else:
            conns.append(connection(f"B{i}", feed, (f"Z{i}", "inlet"), length=1.0))
        conns.append(connection(f"E{i}", (f"Z{i}", "outlet"), (f"D{i}", "port_1"), length=1.0))
    end = ("TC", "branch")
    for j in range(1, n + 1):
        comps.append(valve(f"K{j}", "check"))
        conns.append(connection(f"C{j}", end, (f"K{j}", "inlet"), length=1.0))
        end = (f"K{j}", "outlet")
    comps.append(plug("PE"))
    conns.append(connection("CE", end, ("PE", "port_1"), length=1.0))
    return _standby_to(comps, conns)


def test_one_move_checks_each_link_a_bounded_number_of_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's BE-COST and BE-ADV-1: ``MOVE_CHECKS`` bounds the moves, and each move must
    cost O(links), so that the engine's work is bounded too. Here 8 zones take 2^8 moves (the
    vertical from 2 h(Q, 10 m), admitted at exactly ``MOVE_CHECKS``) and every move drags the
    100 pockets of the dead end along. A move takes the links from a queue: every link once, the
    links of a part again when it starts moving, every link again at a valve's detach (itself a
    counted move), so at most 6 link checks per link and move. B-engine rescanned every link
    after each drag, O(pockets × links) per move: 4,151,012 checks here, against 408,576, and at
    the schema's 1,000 components /solve held a worker 240.8 s past the 45 s budget."""
    calls = _counted(monkeypatch)
    real = sc_module._link_change
    checked = [0]

    def counting(*args: Any, **kwargs: Any) -> Any:
        checked[0] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(sc_module, "_link_change", counting)
    net = _zones_and_pockets(8, 100)
    links = len(build_network(net, fluid_properties(net.fluid)).network.links)
    _assert_vertical(_limit_point(net), ("V1",), 2.0 * h(Q))
    assert calls[0] == MOVE_CHECKS
    assert checked[0] <= 6 * links * calls[0], (checked[0], links, calls[0])


def _expiring(monkeypatch: pytest.MonkeyPatch, budget: Budget, how: str) -> None:
    """Make the request's budget run out (``how``: 'deadline') or its client go ('cancel') as
    soon as the move engine starts, and not before."""
    real = sc_module._drags_freely

    def expire(*args: Any, **kwargs: Any) -> bool:
        if how == "deadline":
            budget.deadline = time.monotonic() - 1.0
        else:
            budget.cancelled.set()
        return bool(real(*args, **kwargs))

    monkeypatch.setattr(sc_module, "_drags_freely", expire)


def test_the_request_s_deadline_stops_the_move_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The engine runs between solves, so it must check the request's time budget itself
    (``budget.check_budget``, the review's BE-COST): a deadline that passes once the engine has
    started stops it, and the point is 'not computed', as one whose solve ran out of time
    (8 zones: 256 moves, each checking the budget). B-engine never checked it, and the point
    gave its vertical however long the engine took."""
    budget = Budget(deadline=time.monotonic() + 3600.0, seconds=45.0)
    _expiring(monkeypatch, budget, "deadline")
    with use_budget(budget):
        at = _limit_point(_prv_zones(8))
    assert at.reason is not None
    assert at.reason.code == "not_computed", at.message


def test_a_client_that_goes_stops_the_move_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """A client's disconnect reaches the engine too: the request stops (SolveCancelledError, as
    in a solve), where B-engine ran the engine to its end."""
    budget = Budget(deadline=None)
    _expiring(monkeypatch, budget, "cancel")
    with use_budget(budget), pytest.raises(SolveCancelledError):
        _limit_point(_prv_zones(8))


# --------------------------------------------------------------------------- the review: order


def _listed_in_reverse(net: Project) -> Project:
    """``net`` with its components and its connections each listed in reverse order."""
    data = net.model_dump(by_alias=True, mode="json")
    data["components"].reverse()
    data["connections"].reverse()
    return Project.model_validate(data)


def _prv_series(n: int, far_first: bool) -> Project:
    """n open PRVs in series between T1 and D1 (Q): T1 -> L4 -> P1 -> S1 (1 m) -> P2 -> … ->
    Pn -> L6 -> D1, Pi set to (40 + n + 1 − i) m of the helpers' fluid. ``far_first``: the
    PRVs and their connections listed from D1's end (the integrator's chain.py)."""
    prvs = [valve(f"P{i}", "prv", setpoint=(41.0 + n - i) * DENSITY * G) for i in range(1, n + 1)]
    conns = [connection("L4", ("T1", "run_outlet"), ("P1", "inlet"), length=10.0)]
    conns += [
        connection(f"S{i}", (f"P{i}", "outlet"), (f"P{i + 1}", "inlet"), length=1.0)
        for i in range(1, n)
    ]
    conns.append(connection("L6", (f"P{n}", "outlet"), ("D1", "port_1"), length=10.0))
    if far_first:
        prvs, conns = prvs[::-1], conns[::-1]
    return _standby_to([*prvs, assigned_flow("D1", Q)], conns)


@pytest.mark.parametrize("far_first", [False, True])
@pytest.mark.parametrize("n", [9, 12, 30])
def test_open_prvs_in_series_take_n_plus_one_moves_in_either_listed_order(
    n: int, far_first: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``test_open_prvs_in_series_each_turn_active_on_the_way_up`` with n PRVs. The engine takes
    the links nearest the moving pump port first, ids breaking ties (a canonical order, the
    review's BE-ORDER), so P1 turns active first; its phase 1 meets P2, nested, and so on, and
    each phase 2 holds the side beyond its valve with no valve left to meet: n + 1 moves however
    the project lists them. B-engine took the links in the order the project listed them, and
    from the far end each phase 2 met the valves nearer the pump again, 2^n moves: past
    ``MOVE_CHECKS`` (n ≥ 9) it refused and kept the head, where listed from the pump it claimed
    the vertical (the integrator's record), so the answer depended on the listing."""
    calls = _counted(monkeypatch)
    net = _prv_series(n, far_first)
    foot = 2.0 * h(Q)
    at = _limit_point(net)
    _assert_vertical(at, ("V1",), foot)
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    assert calls[0] == n + 1
    if n == 9:
        _pinned_vertical(net, Q, foot)


def _zone_chains(k: int, m: int) -> Project:
    """k zones off one header, each through m open PRVs in series (the verifier's fanchain):
    T1 -> H1 -> … -> H(k−1) (tees on 1 m spools), the i-th tee's branch (the last zone off
    H(k−1)'s run outlet) -> Ci_1 (1 m) -> Zi_1 -> Ci_2 -> … -> Zi_m -> Ei (1 m) -> Di (Q/k),
    Zi_j set to (40 + i + m − j) m of the helpers' fluid."""
    comps: list[dict[str, Any]] = []
    conns: list[dict[str, Any]] = []
    feed = ("T1", "run_outlet")
    for i in range(1, k + 1):
        if i < k:
            comps.append(tee(f"H{i}"))
            conns.append(connection(f"S{i}", feed, (f"H{i}", "run_inlet"), length=1.0))
            end, feed = (f"H{i}", "branch"), (f"H{i}", "run_outlet")
        else:
            end = feed
        for j in range(1, m + 1):
            comps.append(valve(f"Z{i}_{j}", "prv", setpoint=(40.0 + i + m - j) * DENSITY * G))
            conns.append(connection(f"C{i}_{j}", end, (f"Z{i}_{j}", "inlet"), length=1.0))
            end = (f"Z{i}_{j}", "outlet")
        comps.append(assigned_flow(f"D{i}", Q / k))
        conns.append(connection(f"E{i}", end, (f"D{i}", "port_1"), length=1.0))
    return _standby_to(comps, conns)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("k", "m"), [(3, 3), (9, 1)])
def test_prv_zones_give_one_answer_in_either_listed_order(
    k: int, m: int, reverse: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Zones keep their cost in any order. Taken nearest the pump first, a zone's valves turn
    active in their order along it, so a move is checked for each count of them, 0 to m, that
    may have reached their settings in each zone, independently of the others': (m + 1)^k
    moves. 3 zones of 3 PRVs in series take 4³ = 64 in either listed order and give the
    vertical, which B-engine admitted listed from the pump and refused listed from the far end
    (the verifier's fanchain). 9 zones of one take 2⁹ and are refused in either order, the head
    2 h(Q, 10 m) kept (a true vertical lost, ``test_the_engine_checks_at_most_move_checks_moves_
    and_then_keeps_the_head``)."""
    calls = _counted(monkeypatch)
    net = _zone_chains(k, m)
    if reverse:
        net = _listed_in_reverse(net)
    at = _limit_point(net)
    if (m + 1) ** k <= MOVE_CHECKS:
        _assert_vertical(at, ("V1",), 2.0 * h(Q))
        assert at.message == _closed("check valve 'V1'", at.reason.open_head)
        assert calls[0] == (m + 1) ** k
    else:
        assert (at.reason, at.message, at.converged) == (None, "", True)
        assert at.head == pytest.approx(2.0 * h(Q), rel=1e-5)
        assert calls[0] <= MOVE_CHECKS


def _pocket_across_a_prv(vp_first: bool) -> Project:
    """The review's network orddrag (BE-ORDER): T1 -> L4 -> PRV VP (60 m of the helpers' fluid,
    open, passing Q) -> L5 (1 m) -> TH1 -> L6 (1 m) -> TH2 -> L7 -> D1 (Q); a pocket TQ (a plug
    PQ on its run outlet) hangs on TH2 by check valve CA (TH2's branch -> La -> CA -> Lb -> TQ)
    and returns to TH1 by check valve CB (TQ's branch -> Ld -> CB -> Le -> TH1's branch), each
    on 1 m spools, both passing nothing. ``vp_first``: VP listed before CA and CB, else after."""
    vp = [valve("VP", "prv", setpoint=60.0 * DENSITY * G)]
    checks = [valve("CA", "check"), valve("CB", "check")]
    comps = (vp + checks if vp_first else checks + vp) + [
        tee("TH1"),
        tee("TH2"),
        tee("TQ"),
        plug("PQ"),
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L4", ("T1", "run_outlet"), ("VP", "inlet"), length=10.0),
        connection("L5", ("VP", "outlet"), ("TH1", "run_inlet"), length=1.0),
        connection("L6", ("TH1", "run_outlet"), ("TH2", "run_inlet"), length=1.0),
        connection("L7", ("TH2", "run_outlet"), ("D1", "port_1"), length=10.0),
        connection("La", ("TH2", "branch"), ("CA", "inlet"), length=1.0),
        connection("Lb", ("CA", "outlet"), ("TQ", "run_inlet"), length=1.0),
        connection("Lc", ("TQ", "run_outlet"), ("PQ", "port_1"), length=1.0),
        connection("Ld", ("TQ", "branch"), ("CB", "inlet"), length=1.0),
        connection("Le", ("CB", "outlet"), ("TH1", "branch"), length=1.0),
    ]
    return _standby_to(comps, conns)


@pytest.mark.parametrize("vp_first", [True, False])
def test_a_pocket_dragged_before_a_detach_stays_put_after_it_in_either_order(
    vp_first: bool,
) -> None:
    """The review's BE-ORDER. At Q, V1 (the cut) is open at zero flow, T1 at R0's 20 m, the head
    2 h(Q, 10 m); VP open passes Q, so TH1 and TH2 lie on its outlet side, the pocket TQ at TH2's
    level (CA open at zero flow, CB closed by L6's loss). Closed, V1 lets T1 rise: VP's outlet
    side rises with it until VP turns active and holds it, the pocket dragged up with it by CA
    and staying put with it after, so every higher head holds. A drag made while the held side
    moved must not outlive the detach: B-engine kept TQ moving after VP held TH1, so CB, from TQ
    into TH1, 'opened' and the move was refused, where VP was listed after CA and CB (the
    pocket met first) and admitted where listed before. 1.6.6 kept one head in both orders."""
    net = _pocket_across_a_prv(vp_first)
    foot = 2.0 * h(Q)
    at = _limit_point(net)
    _assert_vertical(at, ("V1",), foot)
    assert at.message == _closed("check valve 'V1'", at.reason.open_head)
    _pinned_vertical(net, Q, foot)


# --------------------------------------------------------------------------- the review: J2


def _j2(reverse: bool) -> Project:
    """The skeptics' network J2: R1 (20 m) -> L1 -> PU -> L2 -> T1 -> L4 -> D1 (Q); R0 (20 m) ->
    L0 -> FCV V1 of setpoint 0 -> L3 -> T1's branch. ``reverse``: the components and the
    connections listed in reverse (the review's order; the listed one does not converge at the
    limit on the default OpenBLAS kernels)."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        reservoir("R0", level=20.0),
        valve("V1", "fcv", setpoint=0.0),
        assigned_flow("D1", Q),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    if reverse:
        comps.reverse()
        conns.reverse()
    return _net(comps, conns)


@pytest.mark.parametrize("reverse", [False, True])
def test_an_fcv_of_setpoint_zero_across_the_cut_claims_no_one_sided_vertical(
    reverse: bool,
) -> None:
    """The review's BE-J2, older than B-engine. Where J2's limit point converges (listed in
    reverse here; listed as given on OpenBLAS's Haswell kernels), V1 is open at zero flow, T1 at
    R0's 20 m, the head 2 h(Q, 10 m). Lower heads hold too: an FCV of setpoint 0 that reopens
    turns active at zero flow and holds any forward head across it, passing nothing, so T1 can
    fall below R0. ``_lower_may_hold`` reopened V1 as a join, anchored T1 and claimed 'lower'
    from that head (pins 0.05 m to 1 m below it hold); it now leaves such an FCV closed, so no
    one-sided vertical is claimed. Since B-closed (docs/proposals/solver-limits.md §6.3, the
    review's BC-R13) the move engine reads such an FCV as passing nothing whatever the heads
    (``_link_change``), so where the point converges ``_both_ways`` shows a ray each way, and
    where it converges from no start the anchor probe does: 'both' from 2 h(Q, 10 m) in either
    order, where BE-J2 kept the head or 'not converged' (this test's premise, no vertical,
    changed by design: rewritten from ``…_claims_no_vertical``, every pin kept)."""
    net = _j2(reverse)
    at = _limit_point(net)
    assert at.head is None, at.message
    assert at.reason is not None, at.message
    assert (at.reason.code, at.reason.open_head_bound, at.reason.component_ids) == (
        "valve_at_switch",
        "both",
        ("V1",),
    ), at.message
    assert at.reason.open_head == pytest.approx(2.0 * h(Q), rel=1e-5)
    assert _holds(net, Q, at.reason.open_head - 1.0), "1 m below the head does not hold"
    assert _holds(net, Q, at.reason.open_head + 100.0), "100 m above the head does not hold"


# --------------------------------------------------------------------------- the review: a switch


def _fcv_zones(k: int) -> Project:
    """The review's network fcv_zones (BE-ADV-3): R1 (20 m) -> L1 -> PU -> a header of k tees
    (LHi, 1 m), each tee's branch -> LPi (1 m) -> PRV Pi ((40 + i) m of the helpers' fluid) ->
    LZi (1 m) -> Zi (0.002 m³/s) -> the last tee's run outlet -> LF -> FCV VF (0.006 m³/s) ->
    L5 -> R2 (20 m). At 0.006 + 0.002 k m³/s VF passes its setpoint: a switch whose freed part,
    VF held active, holds k open PRVs passing flow."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        valve("VF", "fcv", setpoint=0.006),
        reservoir("R2", level=20.0),
    ]
    conns = [connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0)]
    feed = ("PU", "discharge")
    for i in range(1, k + 1):
        comps += [
            tee(f"H{i}"),
            valve(f"P{i}", "prv", setpoint=(40.0 + i) * DENSITY * G),
            assigned_flow(f"Z{i}", 0.002),
        ]
        conns += [
            connection(f"LH{i}", feed, (f"H{i}", "run_inlet"), length=1.0),
            connection(f"LP{i}", (f"H{i}", "branch"), (f"P{i}", "inlet"), length=1.0),
            connection(f"LZ{i}", (f"P{i}", "outlet"), (f"Z{i}", "port_1"), length=1.0),
        ]
        feed = (f"H{i}", "run_outlet")
    conns += [
        connection("LF", feed, ("VF", "inlet"), length=10.0),
        connection("L5", ("VF", "outlet"), ("R2", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


@pytest.mark.parametrize("k", [8, 9])
def test_a_switch_past_the_move_budget_keeps_its_head(
    k: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's BE-ADV-3, a record: VF at its switch frees the header, whose k PRV zones
    take 2^k moves. With 8 the vertical from the open head is claimed, as on 1.6.6; with 9 the
    test refuses past ``MOVE_CHECKS`` and the point keeps the head, VF kept (``KeptSwitch``),
    where 1.6.6 claimed it: a true vertical withdrawn (pinned 1 m below and 100 m above), a
    loss the budget accepts, not 1.6.6's answer. The open head is VF's 2 h(0.006, 10 m) of L5
    and LF plus L1's h(q, 10 m) and the header's spools, which the test reads as solved."""
    calls = _counted(monkeypatch)
    q = 0.006 + 0.002 * k
    net = _fcv_zones(k)
    at = _alone(net, q)
    assert calls[0] <= MOVE_CHECKS
    if k == 8:
        assert at.reason is not None, at.message
        assert (at.reason.code, at.reason.component_ids, at.reason.open_head_bound) == (
            "valve_at_switch",
            ("VF",),
            "lower",
        )
        return
    assert (at.reason, at.message, at.converged) == (None, "", True)
    assert at.kept_switch == KeptSwitch("VF", "fcv", "above")
    assert at.head is not None
    _pinned_vertical(net, q, at.head)


P_VD = 30.0 * DENSITY * G
"""Pa: the PSV draining the discharge's part in ``_fcv_beside`` (test input), 30 m of the helpers'
fluid."""


def _fcv_beside(drain: bool, curve: list[tuple[float, float]] = CURVE) -> Project:
    """``test_system_curve_reasons``' FCV beside the pump, raised, the mirror of Q3: R1 (20 m) ->
    L1 -> PU -> L2 -> T1 -> L4 -> T2 -> L5 -> D1 (0.02 m³/s); R0 (40 m) -> L0 -> FCV V1
    (0.005 m³/s) -> L3 -> T1's branch; with ``drain``, T2's branch -> L6 -> PSV VD (P_VD) -> L7 ->
    DQ (0.005 m³/s), else a plug P3 on T2's branch; the pump on ``curve``. The pump must pass at
    least D1's and DQ's flows less V1's setpoint: the floor."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T1"),
        tee("T2"),
        reservoir("R0", level=40.0),
        valve("V1", "fcv", setpoint=0.005),
        assigned_flow("D1", 0.02),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L0", ("R0", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L3", ("V1", "outlet"), ("T1", "branch"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L5", ("T2", "run_outlet"), ("D1", "port_1"), length=10.0),
    ]
    if drain:
        comps += [valve("VD", "psv", setpoint=P_VD), assigned_flow("DQ", 0.005)]
        conns += [
            connection("L6", ("T2", "branch"), ("VD", "inlet"), length=10.0),
            connection("L7", ("VD", "outlet"), ("DQ", "port_1"), length=10.0),
        ]
    else:
        comps.append(plug("P3"))
        conns.append(connection("L6", ("T2", "branch"), ("P3", "port_1"), length=10.0))
    return make_project(comps, conns, pump_library=_library(("C1", curve)))


def test_a_switch_whose_heads_lie_below_is_guarded_the_other_way() -> None:
    """The guard's direction −1, Q3's mirror. At the floor V1 passes its setpoint, at its switch,
    delivering into the discharge's part; throttled it lowers T1, so the heads it could hold lie
    below the open one (an 'upper' bound). With T2's branch plugged the floor is 0.015 m³/s, and
    fully open T1 = 40 − 2 h(0.005, 10 m), the head 20 + 2 h(0.015, 10 m) − 2 h(0.005, 10 m):
    nothing bounds T1's fall, and the 'upper' claim stands, as in ``test_system_curve_reasons``.
    With VD draining DQ's 0.005 m³/s from T2 the floor is 0.02 m³/s and the open head 20 +
    2 h(0.02, 10 m) − 2 h(0.005, 10 m); VD passes DQ's flow only while its inlet, T2 −
    h(0.005, L6) = 40 − 3 h(0.005) − h(0.025, L4), stays at or above its held head p_set/(ρg) +
    v²/2g(0.005): below, it turns active and holds T2 there. So only heads down to about 8.8 m
    below the open one hold (a segment), which no one-sided bound says. 1.6.6 claimed the 'upper'
    bound; the engine refuses it (VD would turn active with the pump's own side held), and the
    point keeps the head of the state with V1 held open (``_held_open_switch``), V1 kept at its
    switch, pinned 5 m below (holds) and 15 m below (does not)."""
    free = _alone(_fcv_beside(False), 0.015)
    assert free.reason is not None, free.message
    assert (free.reason.code, free.reason.component_ids, free.reason.open_head_bound) == (
        "valve_at_switch",
        ("V1",),
        "upper",
    )
    open_head = 20.0 + 2.0 * h(0.015) - 2.0 * h(0.005)
    assert free.reason.open_head == pytest.approx(open_head, rel=1e-5)
    net = _fcv_beside(True)
    head = 20.0 + 2.0 * h(Q) - 2.0 * h(0.005)
    margin = 40.0 - 3.0 * h(0.005) - h(0.025) - P_VD / (DENSITY * G) - velocity_head(0.005)
    assert 8.5 < margin < 9.0
    built = build_network(net, fluid_properties(net.fluid))
    floor = flow_limit(built, "PU").floor
    assert floor is not None
    assert (floor.flow, [(c.component_id, cap) for c, cap in floor.elements]) == (
        pytest.approx(Q, rel=1e-12),
        [("V1", 0.005)],
    )
    at = _alone(net, floor.flow)
    assert (at.reason, at.message) == (None, "")
    assert at.head == pytest.approx(head, rel=1e-5)
    assert at.kept_switch == KeptSwitch("V1", "fcv", "below")
    assert _holds(net, Q, head - 5.0)
    assert not _holds(net, Q, head - 15.0)


# --------------------------------------------------------------------------- the duty check


def _psv_loop(p_set: float) -> Project:
    """fuzz_2970's shape: a pump circulating through a PSV, its suction bounded below by a check
    valve from a low reservoir. R0 (40 m) -> L0 -> T0's branch; PU -> L2 -> T0 -> L3 -> PSV VS
    (``p_set``) -> L4 -> T3 -> L1 -> PU; R1 (10 m) -> L5 -> check valve CV -> L6 -> T3's branch;
    the pump on LOOP_CURVE."""
    comps = [
        reservoir("R0", level=40.0),
        pump(),
        tee("T0"),
        valve("VS", "psv", setpoint=p_set),
        tee("T3"),
        reservoir("R1", level=10.0),
        valve("CV", "check"),
    ]
    conns = [
        connection("L0", ("R0", "port_1"), ("T0", "branch"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T0", "run_inlet"), length=10.0),
        connection("L3", ("T0", "run_outlet"), ("VS", "inlet"), length=10.0),
        connection("L4", ("VS", "outlet"), ("T3", "run_inlet"), length=10.0),
        connection("L1", ("T3", "run_outlet"), ("PU", "suction"), length=10.0),
        connection("L5", ("R1", "port_1"), ("CV", "inlet"), length=10.0),
        connection("L6", ("CV", "outlet"), ("T3", "branch"), length=10.0),
    ]
    return make_project(comps, conns, pump_library=_library(("C1", LOOP_CURVE)))


LOOP_CURVE = [(0.0, 25.0), (0.02, 15.0), (0.04, 0.0)]
"""A pump curve (test input) through 15 m at 0.02 m³/s, the PSV loop's duty."""


def psv_loop() -> Project:
    """``_psv_loop`` with VS set so that its inlet is at its setting at 0.02 m³/s: T0 at R0's
    40 m (L0 carries nothing), so p_set/(ρg) = 40 − h(0.02, L3) − v²/2g(0.02)."""
    return _psv_loop((40.0 - h(Q) - velocity_head(Q)) * DENSITY * G)


def prv_closed_loop() -> Project:
    """fuzz_2237's shape: a PRV in series at its switch, a closed PRV with a forward head across
    it inside the discharge's part. R1 (20 m) -> L1 -> PU -> L2 -> T2 -> L3 -> T1 -> L4 -> PRV VR
    -> L5 -> R2 (20 m); T2's branch -> L6 -> PRV PX (5 m of the helpers' fluid) -> L7 -> T3's
    branch; T1's branch -> L8 (300 m) -> T3 -> L9 -> D3 (0.005 m³/s); the pump on CURVE. VR is set
    so that its outlet is at its setting while it passes 0.02 m³/s into R2: p_set/(ρg) = 20 +
    h(0.02, L5) − v²/2g(0.02)."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        tee("T2"),
        tee("T1"),
        valve("VR", "prv", setpoint=(20.0 + h(Q) - velocity_head(Q)) * DENSITY * G),
        reservoir("R2", level=20.0),
        valve("PX", "prv", setpoint=5.0 * DENSITY * G),
        tee("T3"),
        assigned_flow("D3", 0.005),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T2", "run_inlet"), length=10.0),
        connection("L3", ("T2", "run_outlet"), ("T1", "run_inlet"), length=10.0),
        connection("L4", ("T1", "run_outlet"), ("VR", "inlet"), length=10.0),
        connection("L5", ("VR", "outlet"), ("R2", "port_1"), length=10.0),
        connection("L6", ("T2", "branch"), ("PX", "inlet"), length=10.0),
        connection("L7", ("PX", "outlet"), ("T3", "branch"), length=10.0),
        connection("L8", ("T1", "branch"), ("T3", "run_inlet"), length=300.0),
        connection("L9", ("T3", "run_outlet"), ("D3", "port_1"), length=10.0),
    ]
    return _net(comps, conns)


def _kept_words(rise: float, name: str, duty: float, flow: float, side: str = "above") -> str:
    """The system duty check of a duty beyond the point's rise (``side``), the valve kept at its
    switch: it claims the two steady states it shows, the point and the case's solve, and no rise
    between them (method 1.6.8; CLAUDE.md D10)."""
    return (
        f"the rest of the network with the station's flow {flow:.6g} m³/s forced from S to D "
        f"needs a rise of {rise:.6g} m with {name} open at its switch, against the solve's "
        f"{duty:.6g} m (more than 0.5 % or 0.01 m apart): a control at its switch: the solve's "
        f"rise lies {side} the curve's, where the valve, throttled, could hold others, so the rest "
        "of the network has more than one steady state at this flow, these two shown and the rises "
        "between them not; the group system curve shows the one with the valve open"
    )


def test_a_duty_above_a_psv_kept_at_its_switch_is_evidence_of_the_segment() -> None:
    """fuzz_2970's shape. The solve holds VS active at 0.02 m³/s (its inlet at its setting), the
    pump at 15 m on LOOP_CURVE, CV shut. The group system curve's duty point has VS open at its
    switch: fully open, the rise is the loop's loss, 4 h(0.02, 10 m) (T0 at R0's 40 m). Throttled,
    VS lets the suction fall, but CV opens once T3 falls below R1's 10 m, so only rises up to
    30 + 2 h(0.02, 10 m) hold: 1.6.6 claimed every rise above the open one (an over-claim, pinned
    10 m past the top), which the guard now refuses. The duty, 15 m, holds above the kept rise:
    evidence of the segment, and the check says so (the decided words), not that the rest has
    one steady state."""
    net = psv_loop()
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    assert state.pump_results["PU"].operating_flow == pytest.approx(Q, rel=1e-9)
    assert state.pump_results["PU"].operating_head == pytest.approx(15.0, rel=1e-9)
    assert (state.valve_results["VS"].state, state.valve_results["CV"].state) == (
        "active",
        "closed",
    )
    group = group_system_curve(net, ["PU"])
    assert group.duty is not None
    [point] = [p for p in group.system_points if p.is_duty]
    rise = 4.0 * h(Q)
    assert point.reason is None
    assert point.head == pytest.approx(rise, rel=1e-5)
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert check.head == point.head
    assert check.message == _kept_words(point.head, "PSV 'VS'", group.duty.head, group.duty.flow)
    top = 30.0 + 2.0 * h(Q)
    assert _holds(net, Q, top - 1.0)
    assert not _holds(net, Q, top + 10.0)


def test_a_duty_above_a_prv_kept_at_its_switch_is_evidence_of_the_segment() -> None:
    """fuzz_2237's shape. The solve holds VR active passing 0.02 m³/s into R2 and D3 takes
    0.005 m³/s through L8, the pump at 0.025 m³/s on CURVE; PX is closed (its outlet far above its
    5 m) with a forward head across it, h(0.005, 300 m) less h(0.025, L3). The duty point has VR
    open at its switch: fully open, the rise is 2 h(0.02, 10 m) + 3 h(0.025, 10 m). Throttled,
    VR lets the discharge's part rise, PX rising with it on both sides and staying closed
    (pinned 100 m up), so every higher rise holds; but the engine takes a closed PRV with a
    forward head inside the rising part as one that may change (the design's conservative
    choice: a true ray lost, recorded), and the point keeps its rise. The duty's, about 38.6 m,
    holds above it: the check words the segment as for a PSV."""
    net = prv_closed_loop()
    group = group_system_curve(net, ["PU"])
    assert group.duty is not None
    assert group.duty.flow == pytest.approx(0.025, rel=1e-6)
    [point] = [p for p in group.system_points if p.is_duty]
    rise = 2.0 * h(Q) + 3.0 * h(0.025)
    assert point.reason is None
    assert point.head == pytest.approx(rise, rel=1e-5)
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert check.message == _kept_words(point.head, "PRV 'VR'", group.duty.head, group.duty.flow)
    assert _holds(net, group.duty.flow, rise + 100.0)


def fcv_drain() -> Project:
    """``_fcv_beside`` with VD draining DQ, the pump on LOOP_CURVE (15 m at 0.02 m³/s): its duty
    lies at the floor, below the open head, V1 throttled."""
    return _fcv_beside(True, LOOP_CURVE)


def test_a_duty_below_an_fcv_kept_at_its_switch_is_evidence_of_the_segment() -> None:
    """The mirror: on LOOP_CURVE the solve runs the pump at the floor, 0.02 m³/s, at 15 m, V1
    active (throttled) and VD open. The duty's point keeps the head with V1 open at its switch,
    20 + 2 h(0.02, 10 m) − 2 h(0.005, 10 m) (``test_a_switch_whose_heads_lie_below_is_guarded_the_
    other_way``), and the duty's 15 m lies below it, inside the segment VD bounds (about 8.8 m):
    the check says that the solve's rise is a steady state below the curve's, and does not
    agree (1.6.6 agreed on a vertical part, the 'upper' bound)."""
    net = fcv_drain()
    state = solve_project(net, SolveOptions(include_system_curve=False))
    assert state.converged
    assert state.pump_results["PU"].operating_flow == pytest.approx(Q, rel=1e-9)
    assert state.pump_results["PU"].operating_head == pytest.approx(15.0, rel=1e-9)
    assert (state.valve_results["V1"].state, state.valve_results["VD"].state) == ("active", "open")
    group = group_system_curve(net, ["PU"])
    assert group.duty is not None
    [point] = [p for p in group.system_points if p.is_duty]
    head = 20.0 + 2.0 * h(Q) - 2.0 * h(0.005)
    assert point.reason is None
    assert point.head == pytest.approx(head, rel=1e-5)
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert check.message == _kept_words(
        point.head, "FCV 'V1'", group.duty.head, group.duty.flow, "below"
    )


TWO_MAXIMA = [(0.0, 30.0), (0.01, 31.0), (0.02, 29.0), (0.03, 31.0), (0.04, 20.0)]
"""A pump curve (test input) rising at zero flow from a 30 m shutoff head: at the tie, R2 30 m
above R1, the pump is searched for its first crossing (method 1.6.7, slice A) in every solve."""


def _beside_a_tie(net: Project) -> Project:
    """``net`` with a separate line beside it at the tie (test input): YR1 (2 m) -> YL1 (10 m) ->
    YPT on TWO_MAXIMA -> YL2 (20 m) -> YR2 (32 m), so that every solve of the group system
    curve's points searches YPT, and a curve of few points spends its search allowance."""
    data = net.model_dump(by_alias=True, mode="json")
    data["components"] += [
        reservoir("YR1", level=2.0),
        {**pump("YPT"), "curveId": "YC"},
        reservoir("YR2", level=32.0),
    ]
    data["connections"] += [
        connection("YL1", ("YR1", "port_1"), ("YPT", "suction"), length=10.0),
        connection("YL2", ("YPT", "discharge"), ("YR2", "port_1"), length=20.0),
    ]
    data["pumpLibrary"] += _library(("YC", TWO_MAXIMA))
    return Project.model_validate(data)


@pytest.mark.parametrize("build", [psv_loop, prv_closed_loop, fcv_drain])
def test_a_check_the_kept_switch_decides_solves_no_first_start(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The merge of B-engine with slices A, C and F4 (docs/proposals/solver-limits.md §10, *The
    merge of B-engine*). Where the duty's point keeps its rise with a valve kept at its switch and
    the duty lies beyond it on the valve's side, the kept-switch words decide the check; the
    duty's first start alone (``first_start``), which only the check's last words read, is not
    solved. Solved with its answer unused, as merged, it was one more solve of the group system
    curve's that a request counts against the curve's search allowance and the request's bound
    on the run again, and that the methods' left-out items counted (the next test)."""
    pg = importlib.import_module("opensolve_pipe.services.pump_groups")

    def unused(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the duty's first start solved for a check it does not word")

    monkeypatch.setattr(pg, "first_start", unused)
    group = group_system_curve(build(), ["PU"])
    check = group.system_duty_check
    assert check is not None
    assert not check.agrees
    assert ": a control at its switch: the solve's rise lies " in check.message


def test_the_group_methods_count_only_the_curves_points_solves_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: the group's methods item says the search for a first crossing was left out
    of N of the curve's points' solves. Beside a tie line (``_beside_a_tie``) at 3 points, the
    allowance of 3 is spent at the first points and later solves take no search; N is the runs
    left out in the solves of the grid and the limit points (``system_curve_points``), which
    share the curve's allowance as /system-curve's do, flowMax given so that no group curve's
    rises are solved. As merged, the kept-switch check's unused first start (the test above)
    added one: 6 in place of 5. The duty's point, which the pump's own curve does not solve, is
    solved outside that allowance, as the case's solve is (the cross-slice review of the solver
    limits, CR-1: as built through b5aa17d it spent the allowance before the grid)."""
    pg = importlib.import_module("opensolve_pipe.services.pump_groups")
    status_module = importlib.import_module("opensolve_pipe.services.solver.status")
    real = pg.system_curve_points
    left_out: list[int] = []
    outside: list[Any] = []

    def points(*args: Any, **kwargs: Any) -> Any:
        allowance = status_module._allowance.get()
        if allowance is None:  # the duty's point
            outside.append(kwargs.get("rerun"))
            return real(*args, **kwargs)
        before = allowance.left_out
        out = real(*args, **kwargs)
        left_out.append(allowance.left_out - before)
        return out

    monkeypatch.setattr(pg, "system_curve_points", points)
    group = group_system_curve(_beside_a_tie(psv_loop()), ["PU"], flow_max=0.048, num_points=3)
    check = group.system_duty_check
    assert check is not None
    assert ": a control at its switch: the solve's rise lies above" in check.message  # premise
    assert sum(left_out) > 0  # the premise: the allowance is spent
    assert outside == ["aside"]  # the duty's point alone, outside the curve's allowance
    [item] = [i for i in group.methods.items if "search for a first crossing" in i]
    assert item.startswith(
        "The search for a first crossing (method 1.6.7) was left out of "
        f"{sum(left_out)} of the curve's points' solves"
    ), item


# --------------------------------------------------------------------------- the words


def test_the_methods_summary_says_what_the_move_test_admits_and_refuses() -> None:
    """The Pumps section's system-curve item (CLAUDE.md D10: every solve has a methods summary)
    says that a valve at its switch and a cut closed at the limit claim a vertical only where the
    pressure they free moves any distance with no element changing its status, how a one-way
    element at zero flow, a pocket and an open PRV or PSV take that move, and that a point keeps
    its head where heads below may hold, where something may bound the move (a segment may
    hold, or an element is taken as one that may change: the engine's conservative refusals of
    true verticals, the review's F2) or where its move takes more than ``MOVE_CHECKS`` moves to
    show; the moves are counted as sets of valves that may have reached their settings, every
    order among them (F4), taken nearest the pump first (BE-ORDER), per point (BE-COST). A valve
    at its switch can hold heads below where it delivers into the discharge's part (F10). On
    1.6.6 it said the switch could hold 'any higher head' without the move test."""
    state = solve_project(_q3(), SolveOptions(include_system_curve=False))
    pumps = next(s for s in state.trace.methods.sections if s.title == "Pumps")
    [item] = [i for i in pumps.items if i.startswith("System curve of a pump")]
    assert (
        "a control valve in series at its switch, which could also hold the flow throttled with "
        "any higher head (any lower one where it delivers into the discharge's part or draws "
        "from the suction's), or, at that limit, every element across the cut passing no flow"
    ) in item
    assert (
        "the last two only where that pressure can move any distance with no element changing "
        "its status: a one-way element passing no flow bounds the move only where its own rule "
        "would change, a part beyond it with no fixed level moving with it where it must, and an "
        "open PRV or PSV passing flow inside the part that moves holds the side beyond it at its "
        "setting where that side holds no port of the pump, each set of such valves that may "
        "have reached their settings on the way checked (so every order in which they may "
        "reach them), the elements nearest the pump first, up to "
        f"{MOVE_CHECKS} moves for a point; where heads below the one solved may hold too "
        "(above it, at the floor: an FCV passing exactly its setpoint is taken as free to "
        "throttle as the head across it rises), or "  # the review of B-bounds, BB-API-2
        "something may bound that move (only a segment of heads may hold; a closed PRV or PSV "
        "with a forward head, or an open PRV or PSV that is no bridge, inside the part that "
        "moves is taken as one that may change), or showing the move would take more moves "
        "than that, the point keeps the head as solved)"
    ) in item
    assert "so that only a segment of heads holds" not in item
    assert "inf" not in item.split()
    assert "nan" not in item.split()
