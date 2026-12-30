"""Parts of a network that the status rules shut in are re-tested, so that a closed state no rule
would keep does not stand (method 1.6.9; CLAUDE.md D9: closed elements around a closed-off section
are re-tested).

1. A Crane tee whose flowing legs all stop while one leg is held at zero flow: with no flow at all
   the tee loses nothing, so the held leg's port is at the tee's EGL. To 1.6.8 that leg gave no
   bound, the closed PRV beyond it was never re-tested, and /solve converged on a pump dead-headed
   against a PRV that its own rule opens.
2. A forced flow (a system curve's pump, a pump station's virtual link) into a part whose other
   ways all closed in one pass, with an assigned flow in it: to 1.6.8 the point ended 'not
   converged' at flows the network carries.

Expected heads are closed forms of the open state: Darcy–Weisbach with fluids' Colebrook friction
factor, Crane's tee K from fluids, valves without a resistance ideal; never the solver's laws."""

import math
from typing import Any, NamedTuple

import pytest
from fluids.constants import g
from fluids.fittings import K_branch_diverging_Crane
from fluids.friction import Colebrook
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.api import SolveOptions
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project, system_curve

from .helpers import assigned_flow, connection, custom_fluid, make_project, reservoir, tee

RHO, MU, D, EPS = 998.0, 1.0e-3, 0.1, 4.5e-5
"""The helpers' custom fluid and pipe."""


def head_ok(value: float, expected: float) -> bool:
    return abs(value - expected) <= max(0.005 * abs(expected), 0.01)  # D6


def loss(q: float, length: float) -> float:
    """h_f = f (L/D) v|v|/(2g), m."""
    if q == 0.0:
        return 0.0
    v = q / (math.pi * D * D / 4.0)
    f = Colebrook(Re=RHO * abs(v) * D / MU, eD=EPS / D)
    return float(f) * length / D * v * abs(v) / (2.0 * g)


def valve(cid: str, valve_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "type": "valve",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "valveType": valve_type,
        "status": "active",
        "ports": [{"id": p, "nominalSize": D} for p in ("inlet", "outlet")],
        **fields,
    }


def pump() -> dict[str, Any]:
    return {
        "type": "pump",
        "id": "PU",
        "name": "PU",
        "elevation": 0.0,
        "curveId": "C1",
        "status": "on",
        "ports": [{"id": p, "nominalSize": D} for p in ("suction", "discharge")],
    }


# ------------------------------------------------------- a tee with no flow and a held leg


class PrvLine(NamedTuple):
    h1: float
    """m: the suction reservoir."""
    h2: float
    """m: the PRV's outlet reservoir."""
    h3: float
    """m: the check valve's reservoir."""
    setting: float
    """m: the PRV's setting."""
    curve: list[tuple[float, float]]
    lengths: tuple[float, ...]
    """m: L1 to L6."""


NO_FLOW = PrvLine(
    3.0,
    17.0,
    6.0,
    27.0,
    [(0.0, 43.0), (0.03, 26.0), (0.06, 4.0)],
    (40.0, 54.0, 6.0, 45.0, 33.0, 38.0),
)
"""Shut in, its tee's flows were exactly 0 on 1.6.8."""
ROUND_OFF_FLOW = PrvLine(
    8.0,
    22.6,
    6.0,
    32.2,
    [(0.0, 73.1), (0.02, 43.9), (0.04, 7.3)],
    (47.0, 20.0, 46.0, 50.0, 34.0, 46.0),
)
"""Shut in, its tee's flows were some 1e-15 m³/s, Newton's round-off (the slice's review, A)."""


def prv_line(at: PrvLine, loss_model: str) -> Project:
    """R1 -> PU -> tee T1; its branch -> PRV V1 -> R2; R3 -> check valve V2 -> its run outlet. R2
    is below V1's setting, so V1 cannot hold it and is fully open; T1 is above R3, so V2 is
    closed."""
    comps = [
        reservoir("R1", level=at.h1),
        pump(),
        tee("T1", loss_model=loss_model),
        valve("V1", "prv", setpoint=at.setting * RHO * g),
        reservoir("R2", level=at.h2),
        valve("V2", "check"),
        reservoir("R3", level=at.h3),
    ]
    ends = {
        "L1": (("R1", "port_1"), ("PU", "suction")),
        "L2": (("PU", "discharge"), ("T1", "run_inlet")),
        "L3": (("T1", "branch"), ("V1", "inlet")),
        "L4": (("V1", "outlet"), ("R2", "port_1")),
        "L5": (("R3", "port_1"), ("V2", "inlet")),
        "L6": (("V2", "outlet"), ("T1", "run_outlet")),
    }
    conns = [
        connection(cid, a, b, length=length)
        for (cid, (a, b)), length in zip(ends.items(), at.lengths, strict=True)
    ]
    library = [{"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in at.curve]}]
    return make_project(comps, conns, pump_library=library, fluid=custom_fluid(RHO, MU))


@pytest.mark.parametrize("loss_model", ["ideal", "crane"])
@pytest.mark.parametrize("at", [NO_FLOW, ROUND_OFF_FLOW], ids=["no_flow", "round_off_flow"])
def test_a_prv_beyond_a_tee_with_no_flow_opens(at: PrvLine, loss_model: str) -> None:
    """The whole flow turns into the branch: H1 + H(Q) = H2 + losses. The PRV shut, the pump would
    hold the tee at H1 + H(0), above both the setting and R2: no state its rule keeps."""
    assert at.h1 + at.curve[0][1] > at.setting > at.h2 > at.h3  # the premise

    def tee_loss(q: float) -> float:
        if loss_model == "ideal":
            return 0.0
        v = q / (math.pi * D * D / 4.0)
        k = K_branch_diverging_Crane(D_run=D, D_branch=D, Q_run=0.0, Q_branch=q, angle=90.0)
        return float(k) * v * v / (2.0 * g)

    curve = PchipInterpolator(*zip(*at.curve, strict=True))

    def surplus(q: float) -> float:
        lost = math.fsum(loss(q, length) for length in at.lengths[:4]) + tee_loss(q)
        return at.h1 + float(curve(q)) - at.h2 - lost

    expected = brentq(surplus, 1e-6, at.curve[-1][0], xtol=1e-14)
    state = solve_project(prv_line(at, loss_model), SolveOptions(include_system_curve=False))
    assert state.converged, state.convergence.message
    result = state.pump_results["PU"]
    assert result.operating_flow == pytest.approx(expected, rel=0.005)
    assert head_ok(result.operating_head, float(curve(expected)))
    assert state.valve_results["V1"].state == "open"
    assert state.valve_results["V1"].flow == pytest.approx(expected, rel=0.005)
    assert state.valve_results["V2"].state == "closed"
    assert not [f for f in state.flags if f.code == "ISOLATED_SECTION"]


# ------------------------------------------------------------- a forced flow shut in

SUPPLY, HIGH, LOW, DEMAND = 4.0, 38.0, 12.0, 0.01
"""R1, R2 and R3, m; the assigned flow, m³/s."""
FCV_CURVE = [(0.0, 45.0), (0.02, 41.0), (0.04, 27.0)]


def two_fcvs(level: float = HIGH) -> Project:
    """R1 (4 m) -> PU -> T1; T1 -> FCV V1 (0.02) -> R2 (38 m); T1 -> T2 -> a demand of 0.01; R3
    (12 m) -> FCV V2 (0.01) -> T2. Below 0.03 m³/s V1 passes Q − 0.01 fully open, under its
    setpoint, and holds T1 above R3, so V2 is closed. From rest both FCVs run in reverse, R2
    feeding R3, and their rules close them together."""
    comps = [
        reservoir("R1", level=SUPPLY),
        pump(),
        tee("T1"),
        tee("T2"),
        valve("V1", "fcv", setpoint=0.02),
        reservoir("R2", level=level),
        valve("V2", "fcv", setpoint=0.01),
        reservoir("R3", level=LOW),
        assigned_flow("AF", DEMAND),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("T1", "run_inlet"), length=10.0),
        connection("L3", ("T1", "branch"), ("V1", "inlet"), length=10.0),
        connection("L4", ("V1", "outlet"), ("R2", "port_1"), length=50.0),
        connection("L5", ("T1", "run_outlet"), ("T2", "run_inlet"), length=10.0),
        connection("L6", ("R3", "port_1"), ("V2", "inlet"), length=10.0),
        connection("L7", ("V2", "outlet"), ("T2", "branch"), length=10.0),
        connection("L8", ("T2", "run_outlet"), ("AF", "port_1"), length=10.0),
    ]
    library = [{"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in FCV_CURVE]}]
    return make_project(comps, conns, pump_library=library, fluid=custom_fluid(RHO, MU))


def rise(q: float) -> float:
    """The head the network needs across PU at Q, V1 open and V2 closed (``two_fcvs``)."""
    at_tee = HIGH + loss(q - DEMAND, 60.0)
    assert at_tee > LOW  # V2 stays closed: its outlet side is above R3
    return at_tee + loss(q, 10.0) - (SUPPLY - loss(q, 10.0))


def test_a_curve_point_whose_ways_all_closed_in_one_pass_has_its_head() -> None:
    curve = system_curve(two_fcvs(), "PU", flow_min=0.012, flow_max=0.028, num_points=5)
    for p in curve.points:
        assert p.head is not None, p.message
        assert head_ok(p.head, rise(p.flow)), p


def test_the_curve_passes_through_the_solves_operating_point() -> None:
    net = two_fcvs()
    result = solve_project(net, SolveOptions(include_system_curve=False)).pump_results["PU"]
    assert DEMAND < result.operating_flow < 0.03
    assert head_ok(result.operating_head, rise(result.operating_flow))
    [_, p] = system_curve(
        net, "PU", flow_min=0.0, flow_max=result.operating_flow, num_points=2
    ).points
    assert p.head is not None, p.message
    assert head_ok(p.head, result.operating_head)


def test_a_stations_group_system_curve_too() -> None:
    """The station of PU alone: its virtual link carries the forced flow (CLAUDE.md D21)."""
    curve = group_system_curve(two_fcvs(), ["PU"], flow_min=0.012, flow_max=0.028, num_points=5)
    for p in curve.system_points:
        assert p.head is not None, p.message
        assert head_ok(p.head, rise(p.flow)), p


def test_below_the_demand_the_other_way_feeds_it_and_beyond_the_limit_there_is_none() -> None:
    """At 0.004 m³/s the demand needs 0.006 more, which only V2 can pass (V1 passes no reverse
    flow): V2 is open, under its setpoint, and V1 closed against R2. Beyond 0.03, V1 passes no more
    than 0.02 of what the demand leaves and V2 none back: no head, by the limit."""
    points = system_curve(two_fcvs(), "PU", flow_min=0.004, flow_max=0.036, num_points=2).points
    below = LOW - loss(0.006, 20.0) + loss(0.004, 10.0)  # T1: R3 less V2's pipes, plus L5's
    expected = below + loss(0.004, 10.0) - (SUPPLY - loss(0.004, 10.0))
    assert points[0].head is not None, points[0].message
    assert head_ok(points[0].head, expected)
    assert points[1].head is None
    assert points[1].reason is not None
    assert points[1].reason.code == "beyond_limit"


# ------------------------------------------------------- an FCV set to 0 beside a shut-in part


@pytest.mark.parametrize(("setpoint", "flagged"), [(0.0, False), (0.01, True)])
def test_an_fcv_set_to_0_beside_a_closed_off_section_meets_its_setpoint(
    setpoint: float, flagged: bool
) -> None:
    """R1 (10 m) -> FCV V1 -> check valve V2 -> R2 (20 m): V2 is closed against R2, so nothing
    fixes the pressure between the two and V1 closes. Set to 0 m³/s, V1 passes what it is set to
    and no flag says otherwise, as on a line with heads on both sides; set to 0.01 it does not."""
    comps = [
        reservoir("R1", level=10.0),
        valve("V1", "fcv", setpoint=setpoint),
        valve("V2", "check"),
        reservoir("R2", level=20.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L2", ("V1", "outlet"), ("V2", "inlet"), length=10.0),
        connection("L3", ("V2", "outlet"), ("R2", "port_1"), length=10.0),
    ]
    state = solve_project(make_project(comps, conns, fluid=custom_fluid(RHO, MU)))
    assert state.converged, state.convergence.message
    assert all(link.flow == 0.0 for link in state.link_results.values())
    codes = {f.code: f.component_id for f in state.flags}
    assert "ISOLATED_SECTION" in codes  # the premise
    assert codes.get("CHECK_VALVE_CLOSED") == "V2"
    assert (codes.get("CONTROL_VALVE_SETPOINT_NOT_MET") == "V1") == flagged
