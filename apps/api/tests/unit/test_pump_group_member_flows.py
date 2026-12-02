"""Pump groups: the group curve's member points report flows by the solve's own rules (CLAUDE.md
D21; METHOD_VERSION 1.6.5, item 3 G of its review).

A solve reports a flow at round-off level, and every flow in a dead-end tree, as exactly zero
(``services/solver/results.py``'s module docstring; TSD §5). The group curve's points are the
station solved alone at each rise, and each member's flow there is reported by the same rules,
so a member that is on behind a closed valve reads exactly 0.0 at every rise, as its own
``/solve`` result does, and the dashed "beyond its data" run (D21) follows the reported flow,
not the sign of the solver's noise.

The network is the shared fixture's ``lineups-closed-leg``
(``tests/fixtures/pump_groups_input.closed_leg_project``): PA and PB between two ideal tees, the
gate valve VB on PB's discharge isolated, PB on. Expected values, none from solver code:

- **PB's flow is 0.0 at every point** by continuity: PB's leg (b1, PB, b2) ends at the closed
  VB, so no flow can pass it (a dead end), and the reported flow is exactly zero.
- **PB is never beyond its data**: ``curve_a``'s head points (test inputs, read from
  ``derivations_pumps.curve_a``) start at Q = 0, and PB runs at its rated speed, so Q = 0 lies
  within them. A point is drawn dashed only where PA runs beyond its own data.
- **The duty is unchanged**: it is the solve's own values (D21), member for member bit for bit
  (as ``test_pump_groups.test_the_duty_is_the_solve_s_own_values_bit_for_bit``), PB's flow 0.0,
  and the duty check agrees; its member flows are the duty point's.

On 1.6.4 the member points carried the solver's raw flows: PB read between −2.6e-21 and
8.3e-33 m³/s, and the points where that noise was negative were beyond its data, so 7 points
were dashed only because of PB.
"""

import math
from collections.abc import Callable
from typing import Any

import pytest

from opensolve_pipe.models.project import Project
from opensolve_pipe.services.pump_groups import GroupCurve, group_curve
from opensolve_pipe.services.solver import solve_project
from tests.fixtures import pump_groups_input as pgi
from tests.reference import derivations_pumps as dp

MEMBERS = ["PA", "PB"]


@pytest.fixture(scope="module")
def project() -> Project:
    data = pgi.closed_leg_project()
    valve = next(c for c in data["components"] if c["id"] == "VB")
    assert valve["status"] == "isolated", valve  # PB's leg is closed: the premise
    pb = next(c for c in data["components"] if c["id"] == "PB")
    assert pb["status"] == "on", pb
    assert pb["speed"] == 1.0, pb
    return Project.model_validate(data)


@pytest.fixture(scope="module")
def curve(project: Project) -> GroupCurve:
    return group_curve(project, MEMBERS)


def test_every_pb_member_point_is_exactly_zero_and_within_its_data(curve: GroupCurve) -> None:
    gc = curve
    assert gc.converged, gc.message
    assert gc.points
    converged = [p for p in gc.points if p.converged]
    assert len(converged) == len(gc.points), [p.message for p in gc.points if not p.converged]
    data_flows = [p.flow for p in dp.curve_a().points]
    low, high = min(data_flows), max(data_flows)
    assert low == 0.0  # curve_a's data starts at Q = 0 (a test input)
    nonzero: list[tuple[float, float]] = []
    beyond: list[float] = []
    only_pb: list[float] = []
    for p in converged:
        members = {m.pump_id: m for m in p.members}
        assert list(members) == MEMBERS
        pa, pb = members["PA"], members["PB"]
        assert pb.status == "running", pb
        assert pb.speed == 1.0, pb
        if pb.flow != 0.0 or math.copysign(1.0, pb.flow) < 0.0:  # -0.0 reads "-0.0" in JSON
            nonzero.append((p.head, pb.flow))
        assert pb.beyond_data == (not low <= pb.flow / pb.speed <= high), pb
        if pb.beyond_data:
            beyond.append(p.head)
            if not pa.beyond_data:
                only_pb.append(p.head)
    assert (nonzero, beyond, only_pb) == ([], [], []), (
        f"PB's flow is not exactly 0.0 at {len(nonzero)} points (rise, flow) {nonzero}; "
        f"PB is beyond its data at {len(beyond)} rises {beyond}; "
        f"{len(only_pb)} points are beyond data only because of PB, at the rises {only_pb}"
    )


def test_the_duty_is_the_solve_s_own_values(project: Project, curve: GroupCurve) -> None:
    gc = curve
    state = solve_project(project)
    duty, check = gc.duty, gc.duty_check
    assert duty is not None
    assert check is not None
    for m in duty.members:
        pr = state.pump_results[m.pump_id]
        assert (m.flow, m.head, m.speed, m.status) == (
            pr.operating_flow,
            pr.operating_head,
            pr.speed,
            pr.status,
        )
    pb = next(m for m in duty.members if m.pump_id == "PB")
    assert (pb.status, pb.flow) == ("running", 0.0)
    # S is T1's run inlet: the flow into the station is L1's (continuity at the port, within the
    # solver's continuity tolerance CONTINUITY_RTOL = 1e-9, gga.py).
    assert duty.flow == pytest.approx(state.link_results["L1"].flow, rel=1e-9)
    assert check.agrees, check.message
    [marked] = [p for p in gc.points if p.is_duty]
    assert [(m.pump_id, m.flow) for m in check.members] == [
        (m.pump_id, m.flow) for m in marked.members
    ]
    assert {m.pump_id: m.flow for m in check.members}["PB"] == 0.0


@pytest.mark.parametrize("model", ["ideal", "crane"])
def test_a_station_whose_members_all_read_zero_has_a_flow_of_exactly_zero(model: str) -> None:
    """The station's flow at a point is read from the same reported flows as its members
    (1.6.5): in parallel it is their sum within the solver's continuity tolerance, so where every
    member reads exactly 0.0 (a rise above both shutoff heads, or dead-headed) the station's flow
    reads exactly 0.0 too, not the round-off of the raw flows (8.7e-16 m³/s at 45 m on 1.6.4)."""
    gc = group_curve(Project.model_validate(pgi._parallel(model)), MEMBERS)
    assert gc.converged, gc.message
    all_zero = [p for p in gc.points if p.converged and all(m.flow == 0.0 for m in p.members)]
    assert all_zero  # the grid reaches above both shutoff heads (D21 §(h)): the premise
    assert [(p.head, p.flow) for p in all_zero if p.flow != 0.0] == []
    assert gc.duty is not None
    total = math.fsum(m.flow for m in gc.duty.members if m.status == "running")
    assert gc.duty.flow == pytest.approx(total, rel=1e-9, abs=1e-12)


@pytest.mark.parametrize("stopped", [[], ["P4"], ["P3"], ["P1"]])
def test_a_lineup_whose_running_members_all_read_zero_has_a_flow_of_exactly_zero(
    stopped: list[str],
) -> None:
    """Four pumps on a Crane-tee ladder (``lineups``, D24), each lineup's group curve: at the
    shutoff rise every running member reads exactly 0.0, and the station's flow then reads 0.0 too.
    The members' round-off adds up in the header that leads from S, where one link can carry more
    than the reporting floor (10⁻¹⁴ m³/s; on the first 1.6.5 build, −1.15·10⁻¹⁴ m³/s with P4 off
    and 1.01·10⁻¹⁴ with P3 off), so the station's flow is taken as zero within the solver's
    continuity tolerance summed over the station's nodes, the resolution to which the solve
    determines the net flow from S (``pump_groups.point_station_flow``)."""
    data = pgi.lineups_project()
    for comp in data["components"]:
        if comp["id"] in stopped:
            comp["status"] = "off"
    members = ["P1", "P2", "P3", "P4"]
    gc = group_curve(Project.model_validate(data), members)
    assert gc.converged, gc.message
    all_zero = [
        p
        for p in gc.points
        if p.converged and all(m.flow == 0.0 for m in p.members if m.status == "running")
    ]
    assert all_zero  # the grid's top reaches the shutoff head (D21 §(h)): the premise
    assert [(p.head, p.flow) for p in all_zero if p.flow != 0.0] == []


def _lineup(stopped: tuple[str, ...]) -> dict[str, Any]:
    data = pgi.lineups_project()
    for comp in data["components"]:
        if comp["id"] in stopped:
            comp["status"] = "off"
    return data


ZERO_FLOW_STATIONS: dict[str, tuple[Callable[[], dict[str, Any]], list[str]]] = {
    "closed-leg": (pgi.closed_leg_project, MEMBERS),
    "parallel-ideal": (lambda: pgi._parallel("ideal"), MEMBERS),
    "parallel-crane": (lambda: pgi._parallel("crane"), MEMBERS),
    "lineup": (lambda: _lineup(()), ["P1", "P2", "P3", "P4"]),
    "lineup-P4-off": (lambda: _lineup(("P4",)), ["P1", "P2", "P3", "P4"]),
    "lineup-P3-off": (lambda: _lineup(("P3",)), ["P1", "P2", "P3", "P4"]),
}


@pytest.mark.parametrize("name", sorted(ZERO_FLOW_STATIONS))
def test_where_the_station_s_flow_is_zero_every_member_reads_zero(name: str) -> None:
    """At a point where the station's flow is 0.0 (no net flow from S, within the solver's
    continuity tolerance summed over its nodes), every member reads exactly 0.0 too, within its
    data: a member at its shutoff head beside the station's 0.0 does not carry the round-off its
    link kept past one link's reporting floor (on the first 1.6.5 build PA read 1.10·10⁻¹⁴ m³/s
    at 45 m on ``lineups-closed-leg``, and −1.82·10⁻¹⁴, dashed beyond its data, in the web
    fixture's scenario S2 of it; the review of loose ends C, F1). By continuity at S, no flow
    from S means none through the members here (each station's only way from S is through
    them; none has a bypass)."""
    make, members = ZERO_FLOW_STATIONS[name]
    gc = group_curve(Project.model_validate(make()), members)
    assert gc.converged, gc.message
    zero = [p for p in gc.points if p.converged and p.flow == 0.0]
    assert zero  # the grid reaches the shutoff heads (D21 §(h)): the premise
    bad = [
        (p.head, m.pump_id, m.flow, m.beyond_data)
        for p in zero
        for m in p.members
        if m.status == "running"
        and (m.flow != 0.0 or math.copysign(1.0, m.flow) < 0.0 or m.beyond_data)
    ]
    assert bad == []
