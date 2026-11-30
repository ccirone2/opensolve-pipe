"""Pump groups whose station holds a bypass: a way between its inlet and outlet that passes no pump
(CLAUDE.md D21; docs/proposals/loose-ends.md OW-1 option B and CS-5, built in METHOD_VERSION 1.6.4
as loose ends B1). With the pumps removed, S's part is D's; the members' directions are read along
that part: every route between S and D through it passes its separators in one order, and a
member faces S → D when the way through it leaves the part before it returns to it in that order
(``pump_groups._bypass_reading``). S is then the side the members draw from, whatever the case's
flow, and members facing both ways are refused as they are without a bypass. Where an excursion
leaves and returns strictly inside one bead (the part runs round a pump by two routes), nothing is
read and S is, as before, the port the duty's flow enters (the strict condition, a recorded known
limit).

Every expected value is an identity against /solve (the case's own solve), a structural fact of
the network, or a brute force written out here. The networks are ``bypass_stations`` and
``relief_stations``, and the layouts below; the independent reference case is PG12
(tests/reference/test_pump_groups.py)."""

import itertools
import random
from collections import deque
from typing import Any

import pytest

from opensolve_pipe.models.project import Project
from opensolve_pipe.services import pump_groups
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import (
    GroupCurve,
    NotAStationError,
    Station,
    find_station,
    group_curve,
    group_curve_case,
    group_system_curve,
)
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver.builder import build_network
from tests.differential import pump_group_random

from . import bypass_stations as bs
from . import relief_stations as rs
from .helpers import assigned_flow, connection, plug, reservoir, tee
from .test_pump_groups_relief import _close, _cold_points_match

READ_ALONG = "read along the piping that joins their sides (a way between the ports passes no pump)"
"""The refusal's clause where the members were read along a bypass (D10: a refusal carries no
methods section, so the clause says how the direction was read)."""
NOT_READ = (
    "along the piping that joins them the pumps' directions are not read: it runs round a pump by "
    "more than one route, or no pump faces one way only"
)
"""The methods' words for a bypass station whose members are not read."""


def _built(data: dict[str, Any]) -> tuple[Project, Any]:
    project = Project.model_validate(data)
    return project, build_network(project, fluid_properties(project.fluid))


def _station(data: dict[str, Any], members: list[str], **kwargs: Any) -> Station:
    project, built = _built(data)
    return find_station(project, built, members, **kwargs)


def _refusal(
    data: dict[str, Any], members: list[str], **kwargs: Any
) -> list[tuple[str, list[str]]]:
    with pytest.raises(NotAStationError) as info:
        _station(data, members, **kwargs)
    return [(i.code, i.component_ids) for i in info.value.issues]


def _messages(data: dict[str, Any], members: list[str]) -> list[str]:
    with pytest.raises(NotAStationError) as info:
        _station(data, members)
    return [i.message for i in info.value.issues]


def _ports(station: Station) -> tuple[tuple[str, str | None], tuple[str, str | None]]:
    return (
        (station.inlet_port.component_id, station.inlet_port.port_id),
        (station.outlet_port.component_id, station.outlet_port.port_id),
    )


def _curve(data: dict[str, Any], members: list[str], points: int = 9) -> GroupCurve:
    return group_curve(Project.model_validate(data), members, num_points=points)


def _orientation_words(gc: GroupCurve) -> str:
    """The methods' station item, which ends with the orientation sentence."""
    [item] = [i for i in gc.methods.items if i.startswith("Station: ")]
    return item


SUCTION, DELIVERY = ("TS1", "run_inlet"), ("TD2", "run_outlet")
"""``bypass_parallel``'s and ``pg12``'s S and D, the pumps' suction and delivery sides."""


# --------------------------------------------------------------------------- bypass_parallel


@pytest.mark.parametrize("r2_level", [20.0, 60.0])
def test_a_relief_bypass_station_keeps_its_inlet_on_the_pumps_suction_side(
    r2_level: float,
) -> None:
    """OW-1, the owner's option B. At R2 = 20 m the pumps deliver; at 60 m, above what they can
    lift, they close and RV1 carries the flow back from R2 to R1 through the station. S stays
    TS1's run inlet in both: the duty's flow is L1's (continuity at S), negative at 60 m, and its
    rise is EGL(D) − EGL(S) of the case's solve, positive in both."""
    data = rs.bypass_parallel(r2_level)
    state = solve_project(Project.model_validate(data))
    gc = _curve(data, ["P1", "P2"])
    station = gc.station
    assert _ports(station) == (SUCTION, DELIVERY)
    assert station.oriented
    assert station.arrangement == "mixed"
    assert station.bypass
    duty = gc.duty
    assert duty is not None
    l1 = state.link_results["L1"].flow
    assert duty.flow == pytest.approx(l1, rel=1e-9)
    assert (duty.flow < 0.0) == (r2_level == 60.0)
    nodes = state.node_results
    rise = nodes["TD2:run_outlet"].egl - nodes["TS1:run_inlet"].egl
    assert duty.head == pytest.approx(rise, rel=1e-12, abs=1e-12)
    assert duty.head > 0.0
    assert duty.inlet_egl == pytest.approx(nodes["TS1:run_inlet"].egl, rel=1e-12, abs=1e-12)
    relief = state.relief_valve_results["RV1"]
    if r2_level == 60.0:
        assert [state.pump_results[p].status for p in ("P1", "P2")] == ["no_flow", "no_flow"]
        assert [m.status for m in duty.members] == ["no_flow", "no_flow"]
        assert relief.state == "full_lift"
        assert duty.flow == pytest.approx(-relief.flow, rel=1e-9)
    assert gc.duty_check is not None
    assert gc.duty_check.agrees
    # The default range: from the lower of 0 and the duty's rise to every member's shutoff head
    # added (no way through the parts passes a pump: ``ways`` stays empty, an upper bound).
    assert station.ways == ()
    assert gc.head_range is not None
    assert (gc.head_range.min, gc.head_range.max) == (0.0, pytest.approx(2 * rs.SHUTOFF, rel=1e-15))
    assert _cold_points_match(data, gc) == len(gc.points)
    words = _orientation_words(gc)
    assert "so each pump's direction is read along that piping" in words
    assert "The inlet is the side the pumps draw from, whatever the case's flow" in words
    assert "where the flow runs back through the bypass, the station's flow at the duty is " in (
        words
    )
    assert "the inlet is the port the station's flow enters at the duty" not in words


def test_the_curve_of_a_bypass_station_does_not_follow_the_case_flow() -> None:
    """D21: the group curve depends on the rise only. With S on the suction side in both cases,
    the 60 m case (flow back through the bypass) and the 20 m case give the same point at every
    rise they share (D6), the pumps' curve read the right way round in both."""
    low, high = (
        _curve(rs.bypass_parallel(20.0), ["P1", "P2"]),
        _curve(rs.bypass_parallel(60.0), ["P1", "P2"]),
    )
    assert low.station.model() == high.station.model()
    assert _ports(high.station) == (SUCTION, DELIVERY)
    at = {p.head: p for p in low.points}
    shared = [p for p in high.points if p.head in at]
    assert len(shared) >= 9
    for p in shared:
        q = at[p.head]
        assert p.converged, p.head
        assert q.converged, q.head
        assert _close(p.flow, q.flow), (p.head, p.flow, q.flow)
        for m, n in zip(p.members, q.members, strict=True):
            assert _close(m.flow, n.flow), (p.head, m.pump_id, m.flow, n.flow)
    # Below the shutoff head the pumps deliver from S to D: the curve's flow at a zero rise is
    # positive in both, so the 60 m case's curve is not mirrored.
    assert next(p for p in high.points if p.head == 0.0).flow > 0.0


@pytest.mark.parametrize("r2_level", [20.0, 60.0])
def test_the_group_system_curve_of_a_bypass_station(r2_level: float) -> None:
    """The group system curve in the pumps' frame: flowMin is the lower of 0 and the duty's flow,
    so Q_st < 0 at 60 m, where the curve crosses the duty and its check agrees."""
    gc = group_system_curve(
        Project.model_validate(rs.bypass_parallel(r2_level)), ["P1", "P2"], num_points=9
    )
    assert _ports(gc.station) == (SUCTION, DELIVERY)
    assert gc.duty is not None
    assert (gc.duty.flow < 0.0) == (r2_level == 60.0)
    assert gc.flow_range is not None
    assert gc.flow_range.min == min(0.0, gc.duty.flow)
    assert gc.system_duty_check is not None
    assert gc.system_duty_check.agrees
    [at_duty] = [p for p in gc.system_points if p.is_duty]
    assert at_duty.flow == gc.duty.flow
    assert at_duty.head is not None
    assert abs(at_duty.head - gc.duty.head) <= max(0.005 * abs(gc.duty.head), 0.01)


def test_a_scenario_that_sends_the_flow_back_keeps_the_station() -> None:
    """D15 and D21 4d: a case that raises R2 from 20 m to 60 m, sending the flow back through
    the bypass, has the same station as the base case (``sameStation``), its duty at negative
    flow."""
    data = rs.bypass_parallel(20.0)
    data["scenarios"] = [
        {
            "id": "S1",
            "name": "Delivery tank at 60 m",
            "overrides": [
                {"kind": "component", "componentId": "R2", "field": "liquidLevel", "value": 60.0}
            ],
        }
    ]
    project = Project.model_validate(data)
    base, _ = group_curve_case(project, ["P1", "P2"], None, num_points=5)
    raised, result = group_curve_case(project, ["P1", "P2"], "S1", num_points=5)
    assert result is not None
    assert raised.station.model() == base.station.model()
    assert _ports(raised.station) == (SUCTION, DELIVERY)
    assert base.duty is not None
    assert raised.duty is not None
    assert base.duty.flow > 0.0 > raised.duty.flow


# --------------------------------------------------------------------------- CS-5


BYPASSES = ["relief", "pipe", "check"]


@pytest.mark.parametrize("bypass", BYPASSES)
def test_cs5_two_pumps_one_piped_backwards_behind_a_bypass_face_each_other(bypass: str) -> None:
    """CS-5: P2's suction on the discharge header, beside a bypass between the headers. Read
    along the bypass, P1 faces S → D and P2 D → S, as many each way: MEMBERS_OPPOSED."""
    data = bs.headers(2, bypass, ("P2",))
    assert _refusal(data, ["P1", "P2"]) == [("MEMBERS_OPPOSED", ["P1", "P2"])]
    [message] = _messages(data, ["P1", "P2"])
    assert message == (
        "the pumps P1 and P2 face opposite ways between the station's two ports, TS1 "
        f"(run_inlet) and TDB (run_outlet), {READ_ALONG}: a station's pumps all deliver from its "
        "inlet to its outlet"
    )


@pytest.mark.parametrize("bypass", BYPASSES)
@pytest.mark.parametrize("reversed_", ["P1", "P2", "P3"])
def test_cs5_one_of_three_pumps_piped_backwards_is_named(bypass: str, reversed_: str) -> None:
    data = bs.headers(3, bypass, (reversed_,))
    assert _refusal(data, ["P1", "P2", "P3"]) == [("MEMBER_REVERSED", [reversed_])]
    [message] = _messages(data, ["P1", "P2", "P3"])
    assert message == (
        f"the pump {reversed_} faces from the station's outlet TDB (run_outlet) to its inlet TS1 "
        f"(run_inlet), {READ_ALONG}, against the other pumps: a station's pumps all deliver from "
        "its inlet to its outlet"
    )


@pytest.mark.parametrize("bypass", BYPASSES)
def test_cs5_a_reversed_majority_frames_the_station(bypass: str) -> None:
    """P2 and P3 piped backwards: the majority faces from the discharge header, so S is TDB's
    run outlet and P1, the minority, is named."""
    data = bs.headers(3, bypass, ("P2", "P3"))
    assert _refusal(data, ["P1", "P2", "P3"]) == [("MEMBER_REVERSED", ["P1"])]
    [message] = _messages(data, ["P1", "P2", "P3"])
    assert message.startswith(
        "the pump P1 faces from the station's outlet TS1 (run_inlet) to its inlet TDB (run_outlet)"
    )
    assert READ_ALONG in message


@pytest.mark.parametrize("bypass", BYPASSES)
def test_cs5_one_of_four_pumps_piped_backwards_is_named(bypass: str) -> None:
    data = bs.headers(4, bypass, ("P2",))
    assert _refusal(data, ["P1", "P2", "P3", "P4"]) == [("MEMBER_REVERSED", ["P2"])]
    assert READ_ALONG in _messages(data, ["P1", "P2", "P3", "P4"])[0]


@pytest.mark.parametrize("bypass", BYPASSES)
def test_cs5_a_pump_that_is_off_is_read_by_its_piping(bypass: str) -> None:
    """D21: the station is topology only, the same in every case, so a member that is off is
    read along the bypass as the others are: P2 off and piped backwards is named."""
    data = bs.headers(3, bypass, ("P2",))
    next(c for c in data["components"] if c["id"] == "P2")["status"] = "off"
    assert _refusal(data, ["P1", "P2", "P3"]) == [("MEMBER_REVERSED", ["P2"])]


@pytest.mark.parametrize("bypass", BYPASSES)
@pytest.mark.parametrize("n", [2, 3, 4])
def test_cs5_pumps_all_one_way_are_read_along_the_bypass(bypass: str, n: int) -> None:
    """None piped backwards: S is the suction header's port; every one piped backwards: S is on
    the delivery side, where they all draw from."""
    members = [f"P{i}" for i in range(1, n + 1)]
    station = _station(bs.headers(n, bypass), members)
    assert station.oriented
    assert station.bypass
    assert station.arrangement == "mixed"
    assert _ports(station) == (("TS1", "run_inlet"), ("TDB", "run_outlet"))
    turned = _station(bs.headers(n, bypass, tuple(members)), members)
    assert turned.oriented
    assert _ports(turned) == (("TDB", "run_outlet"), ("TS1", "run_inlet"))


# --------------------------------------------------------------------------- adversarial layouts


def _without_relief(data: dict[str, Any]) -> dict[str, Any]:
    """``bypass_parallel`` without RV1 and its legs, TS2's and TD2's branches plugged."""
    data["components"] = [c for c in data["components"] if c["id"] != "RV1"]
    data["connections"] = [c for c in data["connections"] if c["id"] not in ("L5", "L9")]
    data["components"] += [plug("X1"), plug("X2")]
    data["connections"] += [
        connection("LX1", ("TS2", "branch"), ("X1", "port_1"), length=1.0, diameter=rs.D_MAIN),
        connection("LX2", ("TD2", "branch"), ("X2", "port_1"), length=1.0, diameter=rs.D_MAIN),
    ]
    return data


def bypass_round_one_of_two(*reversed_: str) -> dict[str, Any]:
    """``bypass_parallel`` without RV1, and a check valve CV round P1 alone: tees TA on L3 (P1's
    suction line) and TB on L6 (its discharge line), CV from TA's branch to TB's branch."""
    data = _without_relief(rs.bypass_parallel(20.0))
    bs.split(data, "L3", tee("TA"), "run_inlet", "run_outlet")
    bs.split(data, "L6", tee("TB"), "run_inlet", "run_outlet")
    data["components"].append(bs.check_valve("CV"))
    data["connections"] += [
        connection("B1", ("TA", "branch"), ("CV", "inlet"), length=3.0, diameter=rs.D_RELIEF),
        connection("B2", ("CV", "outlet"), ("TB", "branch"), length=3.0, diameter=rs.D_RELIEF),
    ]
    return bs.reverse_pump(data, *reversed_)


def loop_off_the_way(*reversed_: str) -> dict[str, Any]:
    """``bypass_parallel`` and P3 in a loop of its own off TS1's suction line: a tee TL on L2
    whose branch leads through TN, P3 and TM back to TN (TM's branch plugged)."""
    data = rs.bypass_parallel(20.0)
    bs.split(data, "L2", tee("TL"), "run_inlet", "run_outlet")
    data["components"] += [rs.pump("P3"), tee("TM"), plug("X1"), tee("TN")]
    d = rs.D_MAIN
    data["connections"] += [
        connection("LL1", ("TL", "branch"), ("TN", "run_inlet"), length=2.0, diameter=d),
        connection("LL2", ("TN", "run_outlet"), ("P3", "suction"), length=2.0, diameter=d),
        connection("LL3", ("P3", "discharge"), ("TM", "run_inlet"), length=2.0, diameter=d),
        connection("LL4", ("TM", "run_outlet"), ("TN", "branch"), length=2.0, diameter=d),
        connection("LL5", ("TM", "branch"), ("X1", "port_1"), length=2.0, diameter=d),
    ]
    return bs.reverse_pump(data, *reversed_)


def ends_on_the_bypass(*reversed_: str) -> dict[str, Any]:
    """``headers(2)`` and P3 with its ends on the bypass's two legs: from a tee TY on LB2 (after
    RV1, the suction side's leg) to a tee TX on LB1 (before RV1, the discharge side's)."""
    data = bs.headers(2)
    bs.split(data, "LB1", tee("TX"), "run_inlet", "run_outlet")
    bs.split(data, "LB2", tee("TY"), "run_inlet", "run_outlet")
    data["components"].append(rs.pump("P3"))
    data["connections"] += [
        connection("LP3s", ("TY", "branch"), ("P3", "suction"), length=2.0, diameter=rs.D_RELIEF),
        connection("LP3d", ("P3", "discharge"), ("TX", "branch"), length=2.0, diameter=rs.D_RELIEF),
    ]
    return bs.reverse_pump(data, *reversed_)


def tank_whole_inside(*reversed_: str) -> dict[str, Any]:
    """P1 and P2 from R1's two nozzles to TD1, TD1's run outlet → 50 m → R2; a tee TB on P2's
    discharge leg returns to R1's third nozzle through a relief valve BY: the bypass lies inside
    the station whose inlet is R1 taken whole."""
    comps = [
        reservoir("R1", level=2.0, ports=("port_1", "port_2", "port_3")),
        reservoir("R2", level=20.0),
        tee("TD1"),
        tee("TB"),
        rs.pump("P1"),
        rs.pump("P2"),
        rs.relief("BY", 150_000.0),
    ]
    d, dr = rs.D_MAIN, rs.D_RELIEF
    conns = [
        connection("L1", ("R1", "port_1"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L2", ("R1", "port_2"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L3", ("P1", "discharge"), ("TD1", "run_inlet"), length=5.0, diameter=d),
        connection("L4", ("P2", "discharge"), ("TB", "run_inlet"), length=5.0, diameter=d),
        connection("L5", ("TB", "run_outlet"), ("TD1", "branch"), length=5.0, diameter=d),
        connection("L6", ("TB", "branch"), ("BY", "inlet"), length=3.0, diameter=dr),
        connection("L7", ("BY", "outlet"), ("R1", "port_3"), length=3.0, diameter=dr),
        connection("L8", ("TD1", "run_outlet"), ("R2", "port_1"), length=50.0, diameter=d),
    ]
    return bs.reverse_pump(rs._project(comps, conns), *reversed_)


def tank_whole_outside(*reversed_: str) -> dict[str, Any]:
    """P1 and P2 from R1's two nozzles to TD1, then TD2 → R2, and a relief valve RV1 from TD2's
    branch back to R1's third nozzle: the bypass lies outside the station (R1 taken whole to
    TD1's run outlet), which today's parts orient."""
    comps = [
        reservoir("R1", level=2.0, ports=("port_1", "port_2", "port_3")),
        rs.pump("P1"),
        rs.pump("P2"),
        tee("TD1"),
        tee("TD2"),
        rs.relief("RV1", 150_000.0),
        reservoir("R2", level=20.0),
    ]
    d, dr = rs.D_MAIN, rs.D_RELIEF
    conns = [
        connection("L1", ("R1", "port_1"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L2", ("R1", "port_2"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L3", ("P1", "discharge"), ("TD1", "run_inlet"), length=5.0, diameter=d),
        connection("L4", ("P2", "discharge"), ("TD1", "branch"), length=5.0, diameter=d),
        connection("L5", ("TD1", "run_outlet"), ("TD2", "run_inlet"), length=5.0, diameter=d),
        connection("L6", ("TD2", "run_outlet"), ("R2", "port_1"), length=50.0, diameter=d),
        connection("L7", ("TD2", "branch"), ("RV1", "inlet"), length=3.0, diameter=dr),
        connection("L8", ("RV1", "outlet"), ("R1", "port_3"), length=3.0, diameter=dr),
    ]
    return bs.reverse_pump(rs._project(comps, conns), *reversed_)


def hanging_off_the_delivery_tank() -> dict[str, Any]:
    """S and D both reservoirs taken whole (``pump_group_random`` seed 442's pattern): P1 from R1
    to R2; P2 draws from the delivery tank R2 and delivers into the line T1 that runs from R2
    back to R1 (a bypass between the tanks), so it faces from D to S."""
    comps = [
        reservoir("R1", level=3.0, ports=("port_1", "port_2")),
        reservoir("R2", level=3.0, ports=("port_1", "port_2", "port_3")),
        rs.pump("P1"),
        rs.pump("P2"),
        tee("T1"),
    ]
    d = rs.D_MAIN
    conns = [
        connection("L1", ("R1", "port_1"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L2", ("P1", "discharge"), ("R2", "port_1"), length=5.0, diameter=d),
        connection("L3", ("R2", "port_2"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L4", ("P2", "discharge"), ("T1", "branch"), length=5.0, diameter=d),
        connection("L5", ("R2", "port_3"), ("T1", "run_inlet"), length=5.0, diameter=d),
        connection("L6", ("T1", "run_outlet"), ("R1", "port_2"), length=5.0, diameter=d),
    ]
    return rs._project(comps, conns)


def series_with_a_bypass_round_both(*reversed_: str) -> dict[str, Any]:
    """R1 → TA → P1 → P2 → TB → R2, a check valve CV from TA's branch to TB's branch."""
    comps = [
        reservoir("R1", level=2.0),
        tee("TA"),
        rs.pump("P1"),
        rs.pump("P2"),
        tee("TB"),
        bs.check_valve("CV"),
        reservoir("R2", level=20.0),
    ]
    d, dr = rs.D_MAIN, rs.D_RELIEF
    conns = [
        connection("L1", ("R1", "port_1"), ("TA", "run_inlet"), length=5.0, diameter=d),
        connection("L2", ("TA", "run_outlet"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L3", ("P1", "discharge"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L4", ("P2", "discharge"), ("TB", "run_inlet"), length=5.0, diameter=d),
        connection("L5", ("TB", "run_outlet"), ("R2", "port_1"), length=50.0, diameter=d),
        connection("B1", ("TA", "branch"), ("CV", "inlet"), length=3.0, diameter=dr),
        connection("B2", ("CV", "outlet"), ("TB", "branch"), length=3.0, diameter=dr),
    ]
    return bs.reverse_pump(rs._project(comps, conns), *reversed_)


def series_with_a_bypass_round_the_second() -> dict[str, Any]:
    """R1 → P1 → TA → P2 → TB → R2, a check valve CV from TA's branch to TB's branch."""
    comps = [
        reservoir("R1", level=2.0),
        rs.pump("P1"),
        tee("TA"),
        rs.pump("P2"),
        tee("TB"),
        bs.check_valve("CV"),
        reservoir("R2", level=20.0),
    ]
    d, dr = rs.D_MAIN, rs.D_RELIEF
    conns = [
        connection("L1", ("R1", "port_1"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L2", ("P1", "discharge"), ("TA", "run_inlet"), length=5.0, diameter=d),
        connection("L3", ("TA", "run_outlet"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L4", ("P2", "discharge"), ("TB", "run_inlet"), length=5.0, diameter=d),
        connection("L5", ("TB", "run_outlet"), ("R2", "port_1"), length=50.0, diameter=d),
        connection("B1", ("TA", "branch"), ("CV", "inlet"), length=3.0, diameter=dr),
        connection("B2", ("CV", "outlet"), ("TB", "branch"), length=3.0, diameter=dr),
    ]
    return rs._project(comps, conns)


def booster_returning_to_its_own_tank() -> dict[str, Any]:
    """R1 → P1 → TB → P2 → R2, TB's branch through a check valve back to R1's second nozzle."""
    comps = [
        reservoir("R1", level=2.0, ports=("port_1", "port_2")),
        rs.pump("P1"),
        rs.pump("P2"),
        tee("TB"),
        bs.check_valve("CV"),
        reservoir("R2", level=20.0),
    ]
    d, dr = rs.D_MAIN, rs.D_RELIEF
    conns = [
        connection("L1", ("R1", "port_1"), ("P1", "suction"), length=5.0, diameter=d),
        connection("L3", ("P1", "discharge"), ("TB", "run_inlet"), length=5.0, diameter=d),
        connection("L4", ("TB", "run_outlet"), ("P2", "suction"), length=5.0, diameter=d),
        connection("L5", ("P2", "discharge"), ("R2", "port_1"), length=50.0, diameter=d),
        connection("B1", ("TB", "branch"), ("CV", "inlet"), length=3.0, diameter=dr),
        connection("B2", ("CV", "outlet"), ("R1", "port_2"), length=3.0, diameter=dr),
    ]
    return rs._project(comps, conns)


def ladder_bypass(m: int) -> dict[str, Any]:
    """``bypass_parallel`` with RV1's return through a ladder: two rails of m tees between tees
    RA (after RV1) and RB (before TS2's branch), rung i joining the i-th tees' branches (m − 1
    loops in one bead of the bypass, none round a pump)."""
    data = rs.bypass_parallel(20.0)
    data["connections"] = [c for c in data["connections"] if c["id"] != "L5"]
    data["components"] += [tee("RA"), tee("RB")]
    dr = rs.D_RELIEF
    data["connections"] += [
        connection("LRA", ("RV1", "outlet"), ("RA", "run_inlet"), length=1.0, diameter=dr),
        connection("LRB", ("RB", "run_outlet"), ("TS2", "branch"), length=1.0, diameter=dr),
    ]
    for rail, port_a, port_b in (("U", "run_outlet", "run_inlet"), ("W", "branch", "branch")):
        prev = ("RA", port_a)
        for i in range(m):
            data["components"].append(tee(f"{rail}{i}"))
            data["connections"].append(
                connection(
                    f"L{rail}{i}", prev, (f"{rail}{i}", "run_inlet"), length=1.0, diameter=dr
                )
            )
            prev = (f"{rail}{i}", "run_outlet")
        data["connections"].append(
            connection(f"L{rail}end", prev, ("RB", port_b), length=1.0, diameter=dr)
        )
    for i in range(m):
        data["connections"].append(
            connection(f"LR{i}", (f"U{i}", "branch"), (f"W{i}", "branch"), length=1.0, diameter=dr)
        )
    return data


def test_a_bypass_round_one_of_two_pumps() -> None:
    """A check valve round P1 alone, which leaves P2's parts joined to P1's: read along the
    piping, both face S → D; either piped backwards, the two face each other."""
    station = _station(bypass_round_one_of_two(), ["P1", "P2"])
    assert station.oriented
    assert station.bypass
    assert _ports(station) == (SUCTION, ("TD1", "run_outlet"))
    for reversed_ in ("P1", "P2"):
        assert _refusal(bypass_round_one_of_two(reversed_), ["P1", "P2"]) == [
            ("MEMBERS_OPPOSED", ["P1", "P2"])
        ]


@pytest.mark.parametrize("reversed_", [(), ("P3",)])
def test_a_pump_in_a_loop_off_the_way_is_read_neither_way(reversed_: tuple[str, ...]) -> None:
    """P3's two ends hang off one separator (TL's centre): its excursion has no direction, so it
    is read neither way and the station is accepted even with P3 piped backwards, as a member
    in a loop of its own is without a bypass."""
    data = loop_off_the_way(*reversed_)
    station = _station(data, ["P1", "P2", "P3"])
    assert station.oriented
    assert _ports(station) == (SUCTION, DELIVERY)
    _, built = _built(data)
    graph = pump_groups._graph(built)
    members = ["P1", "P2", "P3"]
    sinks, _ = pump_groups._barriers(built, graph, members)
    cut, _ = pump_groups._station_cut(built, graph, members, sinks=sinks)
    shape = pump_groups._shape(built, graph, members, cut)
    read = pump_groups._bypass_reading(built, graph, members, shape)
    assert read is not None
    assert (read.forward, read.against) == (("P1", "P2"), ())


def test_a_pump_on_the_bypass_s_two_legs() -> None:
    """P3 from the bypass's suction-side leg to its discharge-side leg faces S → D with the
    others; piped backwards (beside RV1, the way it relieves), it is named."""
    station = _station(ends_on_the_bypass(), ["P1", "P2", "P3"])
    assert station.oriented
    assert _ports(station) == (("TS1", "run_inlet"), ("TDB", "run_outlet"))
    assert _refusal(ends_on_the_bypass("P3"), ["P1", "P2", "P3"]) == [("MEMBER_REVERSED", ["P3"])]


def test_tee_ladders_with_a_bypass_at_the_end() -> None:
    five = [f"P{i}" for i in range(1, 6)]
    six = [f"P{i}" for i in range(1, 7)]
    station = _station(bs.headers(5), five)
    assert station.oriented
    assert _ports(station) == (("TS1", "run_inlet"), ("TDB", "run_outlet"))
    assert _refusal(bs.headers(6, "relief", ("P4", "P5", "P6")), six) == [("MEMBERS_OPPOSED", six)]
    assert _refusal(bs.headers(6, "relief", ("P6",)), six) == [("MEMBER_REVERSED", ["P6"])]


def test_a_reservoir_taken_whole_as_the_inlet_with_the_bypass_back_into_it() -> None:
    """The bypass returns to R1, S taken whole, from P2's discharge leg: read along it, both
    pumps draw from R1; P2 piped backwards, they face each other."""
    station = _station(tank_whole_inside(), ["P1", "P2"])
    assert station.oriented
    assert station.bypass
    assert _ports(station) == (("R1", None), ("TD1", "run_outlet"))
    assert _refusal(tank_whole_inside("P2"), ["P1", "P2"]) == [("MEMBERS_OPPOSED", ["P1", "P2"])]


def test_a_member_hanging_off_a_boundary_taken_whole() -> None:
    """S and D both tanks taken whole, joined by a bypass: P2 draws from the delivery tank and
    delivers into the piping before the suction tank, so it faces from D to S, against P1:
    MEMBERS_OPPOSED. ``pump_group_random``'s seed 442, pumps P0 and P2, is the same pattern."""
    with pytest.raises(NotAStationError) as info:
        _station(hanging_off_the_delivery_tank(), ["P1", "P2"])
    [only] = info.value.issues
    assert (only.code, only.component_ids) == ("MEMBERS_OPPOSED", ["P1", "P2"])
    assert "reservoir R1 and reservoir R2" in only.message
    assert READ_ALONG in only.message
    data, _, _ = pump_group_random.network(442)
    assert _refusal(data, ["P0", "P2"]) == [("MEMBERS_OPPOSED", ["P0", "P2"])]


@pytest.mark.parametrize(
    ("build", "members", "ports", "arrangement"),
    [
        (
            series_with_a_bypass_round_both,
            ["P1", "P2"],
            (("P1", "suction"), ("P2", "discharge")),
            "series",
        ),
        (
            series_with_a_bypass_round_the_second,
            ["P1", "P2"],
            (("P1", "suction"), ("TB", "run_outlet")),
            "mixed",
        ),
        (tank_whole_outside, ["P1", "P2"], (("R1", None), ("TD1", "run_outlet")), "parallel"),
        (
            booster_returning_to_its_own_tank,
            ["P1", "P2"],
            (("R1", None), ("P2", "discharge")),
            "mixed",
        ),
    ],
)
def test_stations_the_parts_orient_are_unchanged(
    build: Any, members: list[str], ports: Any, arrangement: str
) -> None:
    """S's part is not D's: the parts orient them as on 1.6.3, and the bypass reading never
    runs. The methods say nothing of a bypass: an oriented station gets the read-along sentence
    only where ``Station.bypass`` is set."""
    station = _station(build(), members)
    assert station.oriented
    assert not station.bypass
    assert _ports(station) == ports
    assert station.arrangement == arrangement
    words = _orientation_words(_curve(build(), members, points=5))
    assert "direction is read along that piping" not in words
    assert NOT_READ not in words


def test_stations_the_parts_orient_refuse_as_before() -> None:
    assert _refusal(series_with_a_bypass_round_both("P2"), ["P1", "P2"]) == [
        ("MEMBERS_OPPOSED", ["P1", "P2"])
    ]
    [message] = _messages(tank_whole_outside("P2"), ["P1", "P2"])
    assert READ_ALONG not in message


# --------------------------------------------------------------------------- through other parts


Vertex = tuple[str, str | None]
"""(component, port), or (component, None) for a component's centre, where its ports meet."""


def _definition(
    data: dict[str, Any], members: list[str], s: Vertex, d: Vertex, outside: set[str]
) -> tuple[str, Any]:
    """The verdict of D21's definition of a way (as amended for B1), by brute force: a way is a
    simple path from S to D in the station's graph that enters and leaves each part at most once,
    and a member faces S → D when some way passes it from its suction to its discharge, D → S
    when some way passes it from its discharge to its suction.

    The graph is built here from the project's JSON, not by ``services/``: a vertex per port; a
    member joins its suction to its discharge; every other component's ports meet at its centre;
    every connection but those in ``outside`` (the ones from S and D to the rest of the network)
    joins its two ports. The parts are the graph's pieces without the members. The verdict reads
    the members as ``_shape`` does: one read both ways is named by neither; the majority's
    suction side is S ('accepted', S); as many each way is MEMBERS_OPPOSED naming every member
    read one way; a minority is MEMBER_REVERSED naming it; nothing read one way only, 'not
    read'."""
    adjacent: dict[Vertex, list[tuple[Vertex, str | None, bool]]] = {}

    def join(u: Vertex, v: Vertex, member: str | None = None) -> None:
        adjacent.setdefault(u, []).append((v, member, True))  # True: from suction to discharge
        adjacent.setdefault(v, []).append((u, member, False))

    for comp in data["components"]:
        if comp["id"] in members:
            join((comp["id"], "suction"), (comp["id"], "discharge"), comp["id"])
        else:
            for port in comp["ports"]:
                join((comp["id"], None), (comp["id"], port["id"]))
    for conn in data["connections"]:
        if conn["id"] not in outside:
            join(
                (conn["fromComponentId"], conn["fromPortId"]),
                (conn["toComponentId"], conn["toPortId"]),
            )
    part: dict[Vertex, int] = {}
    for label, start in enumerate(adjacent):
        if start in part:
            continue
        part[start], stack = label, [start]
        while stack:
            u = stack.pop()
            for v, member, _ in adjacent[u]:
                if member is None and v not in part:
                    part[v] = label
                    stack.append(v)
    assert part[s] == part[d]  # a bypass inside: S's part is D's
    faces_d: set[str] = set()
    faces_s: set[str] = set()

    def walk(
        u: Vertex,
        seen: frozenset[Vertex],
        entered: frozenset[int],
        left: frozenset[int],
        along: tuple[tuple[str, bool], ...],
    ) -> None:
        if u == d:
            for member, forward in along:
                (faces_d if forward else faces_s).add(member)
            return
        for v, member, forward in adjacent[u]:
            if v in seen:
                continue
            if member is None:
                walk(v, seen | {v}, entered, left, along)
            elif part[u] not in left and part[v] not in entered:
                step = (*along, (member, forward))
                walk(v, seen | {v}, entered | {part[v]}, left | {part[u]}, step)

    walk(s, frozenset({s}), frozenset(), frozenset(), ())
    toward_d, toward_s = sorted(faces_d - faces_s), sorted(faces_s - faces_d)
    inlet = s
    if len(toward_s) > len(toward_d):
        inlet, toward_d, toward_s = d, toward_s, toward_d
    if not toward_s:
        return ("accepted", inlet) if toward_d else ("not read", None)
    if len(toward_s) == len(toward_d):
        return ("MEMBERS_OPPOSED", sorted(toward_d + toward_s))
    return ("MEMBER_REVERSED", toward_s)


def _verdict(data: dict[str, Any], members: list[str]) -> tuple[str, Any]:
    """``find_station``'s verdict in ``_definition``'s terms, for a station read along a bypass."""
    try:
        station = _station(data, members)
    except NotAStationError as info:
        [only] = info.issues
        assert READ_ALONG in only.message
        return (only.code, only.component_ids)
    assert station.oriented
    assert station.bypass
    return ("accepted", _ports(station)[0])


def a_header_and_two_parts(*reversed_: str) -> dict[str, Any]:
    """A pump-free header R1 (2 m) → TA → TB → TC → R2 (20 m), the bypass, and two other parts:
    Q, the tees Q1 and Q2, and R, the tees RA and RB (RB's run plugged). P1 from TA's branch into
    Q1; P2 from Q1 and P3 from Q2 into RA; P4 from Q2 into TB's branch; P5 from RB into TC's
    branch. Every pipe 5 m of D_MAIN."""
    comps = [reservoir("R1", level=2.0), reservoir("R2", level=20.0), plug("X1")]
    comps += [tee(t) for t in ("TA", "TB", "TC", "Q1", "Q2", "RA", "RB")]
    comps += [rs.pump(f"P{i}") for i in range(1, 6)]
    links = [
        ("L0", ("R1", "port_1"), ("TA", "run_inlet")),
        ("LAB", ("TA", "run_outlet"), ("TB", "run_inlet")),
        ("LBC", ("TB", "run_outlet"), ("TC", "run_inlet")),
        ("LOUT", ("TC", "run_outlet"), ("R2", "port_1")),
        ("L1s", ("TA", "branch"), ("P1", "suction")),
        ("L1d", ("P1", "discharge"), ("Q1", "run_inlet")),
        ("LQ", ("Q1", "run_outlet"), ("Q2", "run_inlet")),
        ("L2s", ("Q1", "branch"), ("P2", "suction")),
        ("L2d", ("P2", "discharge"), ("RA", "run_inlet")),
        ("L3s", ("Q2", "branch"), ("P3", "suction")),
        ("L3d", ("P3", "discharge"), ("RA", "branch")),
        ("L4s", ("Q2", "run_outlet"), ("P4", "suction")),
        ("L4d", ("P4", "discharge"), ("TB", "branch")),
        ("LR", ("RA", "run_outlet"), ("RB", "run_inlet")),
        ("L5s", ("RB", "branch"), ("P5", "suction")),
        ("L5d", ("P5", "discharge"), ("TC", "branch")),
        ("LX", ("RB", "run_outlet"), ("X1", "port_1")),
    ]
    conns = [connection(i, a, b, length=5.0, diameter=rs.D_MAIN) for i, a, b in links]
    return bs.reverse_pump(rs._project(comps, conns), *reversed_)


def three_into_a_dead_end(*reversed_: str) -> dict[str, Any]:
    """The pump-free header R1 (2 m) → TA → TB → TC → R2 (20 m), and three pumps from its tees'
    branches into a dead-end part Q, the tees Q1 and Q2 (Q2's run plugged): P1 from TA and P2
    from TB into Q1, P3 from TC into Q2. Every pipe 5 m of D_MAIN."""
    comps = [reservoir("R1", level=2.0), reservoir("R2", level=20.0), plug("X1")]
    comps += [tee(t) for t in ("TA", "TB", "TC", "Q1", "Q2")]
    comps += [rs.pump(f"P{i}") for i in range(1, 4)]
    links = [
        ("L0", ("R1", "port_1"), ("TA", "run_inlet")),
        ("LAB", ("TA", "run_outlet"), ("TB", "run_inlet")),
        ("LBC", ("TB", "run_outlet"), ("TC", "run_inlet")),
        ("LOUT", ("TC", "run_outlet"), ("R2", "port_1")),
        ("L1s", ("TA", "branch"), ("P1", "suction")),
        ("L1d", ("P1", "discharge"), ("Q1", "run_inlet")),
        ("L2s", ("TB", "branch"), ("P2", "suction")),
        ("L2d", ("P2", "discharge"), ("Q1", "branch")),
        ("LQ", ("Q1", "run_outlet"), ("Q2", "run_inlet")),
        ("L3s", ("TC", "branch"), ("P3", "suction")),
        ("L3d", ("P3", "discharge"), ("Q2", "branch")),
        ("LX", ("Q2", "run_outlet"), ("X1", "port_1")),
    ]
    conns = [connection(i, a, b, length=5.0, diameter=rs.D_MAIN) for i, a, b in links]
    return bs.reverse_pump(rs._project(comps, conns), *reversed_)


def a_train_in_one_leg(*reversed_: str, bead: bool = False) -> dict[str, Any]:
    """``bypass_parallel`` (RV1 the bypass) with a series train in P1's leg: P1 → TM → P3 → TD1,
    TM's branch plugged, P2 in the other leg. P1 and P3 meet in a part of their own, TM's, so
    the way through them leaves P0 through P1 and returns through P3. With ``bead``, P1 draws
    from inside a loop of the suction header: L2 split by tees TX and K2 in turn, a pipe LK from
    TS1's branch to K2's branch, P1's suction line L3 from TX's branch."""
    data = rs.bypass_parallel(20.0)
    data["components"] += [rs.pump("P3"), tee("TM"), plug("XM")]
    l6 = next(c for c in data["connections"] if c["id"] == "L6")
    l6["toComponentId"], l6["toPortId"] = "TM", "run_inlet"
    d = rs.D_MAIN
    data["connections"] += [
        connection("LM", ("TM", "run_outlet"), ("P3", "suction"), length=5.0, diameter=d),
        connection("LM2", ("P3", "discharge"), ("TD1", "run_inlet"), length=5.0, diameter=d),
        connection("LMX", ("TM", "branch"), ("XM", "port_1"), length=1.0, diameter=d),
    ]
    if bead:
        for t, conn_id in (("TX", "L2"), ("K2", "L2x")):
            bs.split(data, conn_id, tee(t), "run_inlet", "run_outlet")
        l3 = next(c for c in data["connections"] if c["id"] == "L3")
        l3["fromComponentId"] = "TX"
        data["connections"].append(
            connection("LK", ("TS1", "branch"), ("K2", "branch"), length=5.0, diameter=d)
        )
    return bs.reverse_pump(data, *reversed_)


def a_header_and_three_parts(*reversed_: str) -> dict[str, Any]:
    """``a_header_and_two_parts`` with a part Z of its own between P1 and Q: P1 from TA's branch
    into a tee Z (its branch plugged), P6 from Z's run into Q1. Q is then the second other part
    the way through P1 enters."""
    data = a_header_and_two_parts()
    data["connections"] = [c for c in data["connections"] if c["id"] != "L1d"]
    data["components"] += [tee("Z"), plug("XZ"), rs.pump("P6")]
    d = rs.D_MAIN
    data["connections"] += [
        connection("L1d", ("P1", "discharge"), ("Z", "run_inlet"), length=5.0, diameter=d),
        connection("L6s", ("Z", "run_outlet"), ("P6", "suction"), length=5.0, diameter=d),
        connection("L6d", ("P6", "discharge"), ("Q1", "run_inlet"), length=5.0, diameter=d),
        connection("LZX", ("Z", "branch"), ("XZ", "port_1"), length=1.0, diameter=d),
    ]
    return bs.reverse_pump(data, *reversed_)


def recirculating(*reversed_: str) -> dict[str, Any]:
    """``headers(3)`` with P3 in a loop that two more pumps close: P3 draws through a tee TX off
    TS3's branch and delivers into a tee QA (another part); P4 runs from QA's run to TD2's branch,
    where P3 delivered; P5 from QA's branch back into TX's branch, so it draws from P3's
    discharge and delivers into P3's suction line."""
    data = bs.headers(3)
    data["connections"] = [c for c in data["connections"] if c["id"] not in ("LP3s", "LP3d")]
    data["components"] += [tee("TX"), tee("QA"), rs.pump("P4"), rs.pump("P5")]
    d = rs.D_MAIN
    data["connections"] += [
        connection("LX", ("TS3", "branch"), ("TX", "run_inlet"), length=5.0, diameter=d),
        connection("LP3s", ("TX", "run_outlet"), ("P3", "suction"), length=5.0, diameter=d),
        connection("LP3d", ("P3", "discharge"), ("QA", "run_inlet"), length=5.0, diameter=d),
        connection("LP4s", ("QA", "run_outlet"), ("P4", "suction"), length=5.0, diameter=d),
        connection("LP4d", ("P4", "discharge"), ("TD2", "branch"), length=5.0, diameter=d),
        connection("LP5s", ("QA", "branch"), ("P5", "suction"), length=5.0, diameter=d),
        connection("LP5d", ("P5", "discharge"), ("TX", "branch"), length=5.0, diameter=d),
    ]
    return bs.reverse_pump(data, *reversed_)


def recirculating_on_the_line(*reversed_: str) -> dict[str, Any]:
    """``bypass_parallel`` (RV1 the bypass) with the same loop off its suction line: a tee TL on
    L2 whose branch leads to a tee TN; P3 from TN's run into a tee Q1 (another part); P4 from
    Q1's branch to a tee TQ on L8 (between TD1 and TD2); P5 from Q1's run back into TN's
    branch."""
    data = rs.bypass_parallel(20.0)
    bs.split(data, "L2", tee("TL"), "run_inlet", "run_outlet")
    bs.split(data, "L8", tee("TQ"), "run_inlet", "run_outlet")
    data["components"] += [rs.pump("P3"), rs.pump("P4"), rs.pump("P5"), tee("TN"), tee("Q1")]
    d = rs.D_MAIN
    data["connections"] += [
        connection("LN", ("TL", "branch"), ("TN", "run_inlet"), length=2.0, diameter=d),
        connection("L3s", ("TN", "run_outlet"), ("P3", "suction"), length=2.0, diameter=d),
        connection("L3d", ("P3", "discharge"), ("Q1", "run_inlet"), length=2.0, diameter=d),
        connection("L4s", ("Q1", "branch"), ("P4", "suction"), length=2.0, diameter=d),
        connection("L4d", ("P4", "discharge"), ("TQ", "branch"), length=2.0, diameter=d),
        connection("L5s", ("Q1", "run_outlet"), ("P5", "suction"), length=2.0, diameter=d),
        connection("L5d", ("P5", "discharge"), ("TN", "branch"), length=2.0, diameter=d),
    ]
    return bs.reverse_pump(data, *reversed_)


HEADER_S, HEADER_D = ("TA", "run_inlet"), ("TC", "run_outlet")
"""The header layouts' S and D, the ports joined to R1 and R2."""


@pytest.mark.parametrize(
    ("reversed_", "verdict"),
    [
        ((), ("accepted", HEADER_S)),
        (("P2",), ("MEMBER_REVERSED", ["P2"])),
        (("P3",), ("MEMBER_REVERSED", ["P3"])),
        (("P5",), ("MEMBER_REVERSED", ["P5"])),
    ],
)
def test_a_way_enters_each_other_part_once(reversed_: tuple[str, ...], verdict: Any) -> None:
    """The definition's 'each part at most once' (D21, B1). P3 piped backwards, from R into Q:
    its only ways run TA → P1 → Q → P3 → R → P5 → TC, through P3 from discharge to suction, so it
    faces D → S and is named. A walk that entered Q twice would also pass it TA → P1 → Q → P2 →
    R → P3 → Q → P4 → TB, from suction to discharge, read it both ways and name neither; P2
    piped backwards likewise. P5 piped backwards is named alone; entering Q twice would read P2
    and P3 both ways and leave P1 against P5, MEMBERS_OPPOSED."""
    members = [f"P{i}" for i in range(1, 6)]
    data = a_header_and_two_parts(*reversed_)
    assert _definition(data, members, HEADER_S, HEADER_D, {"L0", "LOUT"}) == verdict
    assert _verdict(data, members) == verdict


@pytest.mark.parametrize(
    ("reversed_", "verdict"),
    [
        ((), ("accepted", HEADER_S)),
        (("P1",), ("MEMBER_REVERSED", ["P1"])),
        (("P2",), ("MEMBER_REVERSED", ["P2"])),
        (("P3",), ("MEMBER_REVERSED", ["P3"])),
        (("P4",), ("accepted", HEADER_S)),
        (("P5",), ("MEMBER_REVERSED", ["P5"])),
        (("P6",), ("MEMBER_REVERSED", ["P6"])),
    ],
)
def test_a_way_enters_a_later_part_once(reversed_: tuple[str, ...], verdict: Any) -> None:
    """'Each other part at most once' past the first part a way enters (D21, B1). With a part Z
    of its own between P1 and Q, the way through P1 enters Z first and Q second: TA → P1 → Z →
    P6 → Q. P2 piped backwards, its ways run TA → P1 → Z → P6 → Q → P2 → R → P5 → TC and TA →
    TB → P4 → Q → P2 → R → P5 → TC, both from its discharge to its suction: it faces D → S and is
    named. A walk that entered Q a second time would also pass it TA → P1 → Z → P6 → Q → P3 → R
    → P2 → Q → P4 → TB, from suction to discharge, read it both ways and name neither. P1, P3,
    P5 and P6 piped backwards are each named alone; P4, read both ways however it is piped, is
    never named."""
    members = [f"P{i}" for i in range(1, 7)]
    data = a_header_and_three_parts(*reversed_)
    assert _definition(data, members, HEADER_S, HEADER_D, {"L0", "LOUT"}) == verdict
    assert _verdict(data, members) == verdict


@pytest.mark.parametrize(
    ("reversed_", "verdict"),
    [((), ("MEMBERS_OPPOSED", ["P1", "P3"])), (("P3",), ("accepted", HEADER_S))],
)
def test_a_member_read_both_ways_is_named_by_neither(
    reversed_: tuple[str, ...], verdict: Any
) -> None:
    """Three pumps into a dead end (D21, B1: a member read both ways faces neither). Its ways are
    TA → P1 → Q → P2 → TB, TA → P1 → Q → P3 → TC and TA → TB → P2 → Q → P3 → TC: P1 faces S → D,
    P3 D → S and P2 both ways, so P1 and P3 face each other, MEMBERS_OPPOSED (counting P2 with
    P1 would name P3 alone). P3 piped backwards, P1 and P3 face S → D and P2 still both ways:
    accepted, S at TA."""
    members = ["P1", "P2", "P3"]
    data = three_into_a_dead_end(*reversed_)
    assert _definition(data, members, HEADER_S, HEADER_D, {"L0", "LOUT"}) == verdict
    assert _verdict(data, members) == verdict


@pytest.mark.parametrize(
    ("build", "delivery", "outside"),
    [
        (recirculating, ("TDB", "run_outlet"), {"L1", "LOUT"}),
        (recirculating_on_the_line, DELIVERY, {"L1", "L10"}),
    ],
    ids=["at_a_header_tee", "on_the_suction_line"],
)
@pytest.mark.parametrize(
    ("reversed_", "verdict"),
    [
        ((), ("MEMBER_REVERSED", ["P5"])),
        (("P5",), ("accepted", SUCTION)),
        (("P3",), ("MEMBER_REVERSED", ["P3", "P5"])),
        (("P4",), ("MEMBER_REVERSED", ["P4", "P5"])),
        (("P3", "P5"), ("MEMBER_REVERSED", ["P3"])),
    ],
)
def test_an_excursion_off_one_separator_gives_no_direction(
    reversed_: tuple[str, ...], verdict: Any, build: Any, delivery: Vertex, outside: set[str]
) -> None:
    """An excursion with both ends at or off one separator has no direction, and its members are
    not read by it (D21, B1). P5 draws from P3's discharge and delivers into P3's suction line,
    so the loop out through P3 and back through P5 (or the reverse) leaves and returns at TX
    (on the line, TN), off one separator, TS3's centre (TL's): no way passes it, since a way
    would meet TX twice. P5's way runs S → TX → P5, from its discharge to its suction → QA (Q1)
    → P4 → D: it faces D → S and is named; piped backwards, it faces S → D with the others. P3
    or P4 piped backwards is named beside P5, and with P3 and P5 both, P3 alone. Read as
    running either way, the loop would read P3 and P5 both ways, and neither would be named."""
    members = [f"P{i}" for i in range(1, 6)]
    data = build(*reversed_)
    assert _definition(data, members, SUCTION, delivery, outside) == verdict
    assert _verdict(data, members) == verdict


@pytest.mark.parametrize("bead", [False, True])
@pytest.mark.parametrize(
    ("reversed_", "verdict"),
    [
        ((), ("accepted", SUCTION)),
        (("P1",), ("MEMBER_REVERSED", ["P1"])),
        (("P3",), ("MEMBER_REVERSED", ["P3"])),
        (("P2",), ("MEMBER_REVERSED", ["P2"])),
        (("P1", "P3"), ("MEMBER_REVERSED", ["P2"])),
        (("P1", "P2", "P3"), ("accepted", DELIVERY)),
    ],
)
def test_a_series_train_in_one_leg_is_read_through_its_own_part(
    reversed_: tuple[str, ...], verdict: Any, bead: bool
) -> None:
    """An excursion through another part: the way TS1 → P1 → TM → P3 → TD1 → TD2 leaves P0 at
    TS1 through P1 and returns to it at TD1, off TD2, through P3, in the separators' order, so
    P1 and P3 face S → D with P2. Either of the train piped backwards is named; both, they frame
    the station and P2 is named; all three, S is on the delivery side. With P1 drawing from
    inside a bead, the same: its excursion's other end lies past the bead, and P1 is passed once
    (an excursion out through P1 and straight back through it would have both ends at that one
    point inside the bead, undecided, and leave the station unread)."""
    members = ["P1", "P2", "P3"]
    data = a_train_in_one_leg(*reversed_, bead=bead)
    assert _definition(data, members, SUCTION, DELIVERY, {"L1", "L10"}) == verdict
    assert _verdict(data, members) == verdict


# --------------------------------------------------------------------------- the strict condition


@pytest.mark.parametrize("reversed_", [(), ("P2",), ("P1",)])
def test_two_bypasses_leave_the_pumps_unread(reversed_: tuple[str, ...]) -> None:
    """The known limit (B1's strict condition): with a second bypass, the piping that joins the
    headers runs round P2 and P3 by two routes, so their excursions lie strictly inside one bead
    and nothing is read. S is, as on 1.6.3, the port the duty's flow enters: TS1's run inlet
    where L1 carries the flow in, TDB's run outlet where L1 carries it out. A pump piped
    backwards is not refused (P2), nor does P1 alone frame the station."""
    data = bs.two_bypasses(reversed_)
    members = ["P1", "P2", "P3"]
    station = _station(data, members)
    assert not station.oriented
    assert station.bypass
    state = solve_project(Project.model_validate(data))
    l1 = state.link_results["L1"].flow
    gc = _curve(data, members, points=5)
    assert not gc.station.oriented
    entry = ("TS1", "run_inlet") if l1 > 0.0 else ("TDB", "run_outlet")
    assert _ports(gc.station)[0] == entry
    assert gc.duty is not None
    assert gc.duty.flow > 0.0
    assert gc.duty.flow == pytest.approx(abs(l1), rel=1e-9)
    if reversed_ == ("P1",):
        assert entry == ("TDB", "run_outlet")
    words = _orientation_words(gc)
    assert NOT_READ in words
    assert "the inlet is the port the station's flow enters at the duty" in words


# --------------------------------------------------------------------------- the positions


def _reach(adjacent: dict[int, list[int]], start: int, blocked: set[int]) -> set[int]:
    if start in blocked:
        return set()
    seen, queue = {start}, deque([start])
    while queue:
        u = queue.popleft()
        for v in adjacent.get(u, ()):
            if v not in seen and v not in blocked:
                seen.add(v)
                queue.append(v)
    return seen


def _positions_by_definition(
    adjacent: dict[int, list[int]], s: int, d: int
) -> tuple[list[int], dict[int, int]]:
    """The separators and positions by their definition (D21 as amended for B1): the separators
    are S, D and every vertex whose removal leaves S and D apart, in the order of any S–D path;
    A_j is what S reaches without c_j, B_j what D reaches without it, and pos(x) is twice the
    number of j with x in B_j plus the number of j with x = c_j or x in neither A_j nor B_j."""
    vertices = set(adjacent) | {s, d}
    cuts = {c for c in vertices - {s, d} if d not in _reach(adjacent, s, {c})}
    seps = sorted({s, d} | cuts, key=lambda c: len(_reach(adjacent, s, {c})))
    sides = [(_reach(adjacent, s, {c}), _reach(adjacent, d, {c})) for c in seps]
    pos = {
        x: sum(
            2 if x in after else 1 if x == c or x not in before else 0
            for c, (before, after) in zip(seps, sides, strict=True)
        )
        for x in vertices
    }
    return seps, pos


def _linked(adjacent: dict[int, list[int]], s: int, x: int, y: int, d: int) -> bool:
    """Whether vertex-disjoint paths S..x and y..D exist: every simple path S..x (exhaustive),
    then a breadth-first search y..D that avoids it."""
    found = False

    def walk(u: int, seen: set[int]) -> None:
        nonlocal found
        if found:
            return
        if u == x:
            found = d in _reach(adjacent, y, seen)
            return
        for v in adjacent.get(u, ()):
            if v not in seen:
                seen.add(v)
                walk(v, seen)
                seen.discard(v)

    walk(s, {s})
    return found


def _random_part(rng: random.Random) -> tuple[dict[int, list[int]], int, int]:
    """A small connected graph: a random tree, some chords and parallel links, and two
    terminals S and D."""
    n = rng.randint(2, 11)
    edges = [(rng.randrange(i), i) for i in range(1, n)]
    for _ in range(rng.randint(0, 4)):
        u, v = rng.randrange(n), rng.randrange(n)
        if u != v:
            edges.append((u, v))
    adjacent: dict[int, list[int]] = {}
    for u, v in edges:
        adjacent.setdefault(u, []).append(v)
        adjacent.setdefault(v, []).append(u)
    s, d = rng.sample(range(n), 2)
    return adjacent, s, d


def test_the_positions_equal_their_definition_and_decide_the_linkage() -> None:
    """``_positions``' linear sweep against the removal-by-removal definition on seeded random
    small graphs; and where the positions decide (different, or one odd position), the
    2-linkage by exhaustive search equals their answer: S..x and y..D disjoint exactly when
    pos(x) < pos(y) (Menger)."""
    rng = random.Random(20261130)
    decided = beads = 0
    for _ in range(1500):
        adjacent, s, d = _random_part(rng)
        seps, pos = pump_groups._positions(adjacent, s, d)
        want_seps, want_pos = _positions_by_definition(adjacent, s, d)
        assert seps == want_seps, (adjacent, s, d)
        assert pos == want_pos, (adjacent, s, d)
        for x, y in itertools.permutations(sorted(pos), 2):
            if pos[x] == pos[y] and pos[x] % 2 == 0:
                beads += 1
                continue
            decided += 1
            assert _linked(adjacent, s, x, y, d) == (pos[x] < pos[y]), (adjacent, s, d, x, y)
    assert decided > 10_000
    assert beads > 1_000


def _subcubic(rng: random.Random) -> tuple[list[tuple[int, int]], list[int]] | None:
    """A graph shaped like a station's member-free part (exact's property test): tee centres of
    three legs, each leg a port joined to one other port (a connection) or through a two-port
    element; four terminals, legs left with one link (a member's end, or a place)."""
    vertices = 0
    edges: list[tuple[int, int]] = []
    legs: list[int] = []
    for _ in range(rng.randint(1, 8)):
        centre = vertices
        vertices += 1
        for _ in range(3):
            edges.append((centre, vertices))
            legs.append(vertices)
            vertices += 1
    rng.shuffle(legs)
    if len(legs) < 4:
        return None
    terminals = [legs.pop() for _ in range(4)]
    while len(legs) >= 2:
        a, b = legs.pop(), legs.pop()
        if rng.random() < 0.3:
            edges += [(a, vertices), (vertices, vertices + 1), (vertices + 1, b)]
            vertices += 2
        else:
            edges.append((a, b))
    return edges, terminals


def test_the_positions_decide_the_linkage_on_subcubic_parts() -> None:
    """Exact's four-terminal property test, restricted to the pairs the positions decide: on
    random subcubic graphs with S, D, x and y four distinct ports, pos(x) < pos(y) exactly when
    vertex-disjoint S..x and y..D exist, and pos(y) < pos(x) exactly when S..y and x..D do."""
    rng = random.Random(20261129)
    checked = decided = 0
    while checked < 4000:
        graph = _subcubic(rng)
        if graph is None:
            continue
        edges, (x, y, s, d) = graph
        adjacent: dict[int, list[int]] = {}
        for u, v in edges:
            adjacent.setdefault(u, []).append(v)
            adjacent.setdefault(v, []).append(u)
        component = _reach(adjacent, s, set())
        if not {x, y, d} <= component:
            continue
        checked += 1
        part = {u: vs for u, vs in adjacent.items() if u in component}
        _, pos = pump_groups._positions(part, s, d)
        if pos[x] == pos[y] and pos[x] % 2 == 0:
            continue
        decided += 1
        assert _linked(part, s, x, y, d) == (pos[x] < pos[y]), (edges, x, y, s, d)
        assert _linked(part, s, y, x, d) == (pos[y] < pos[x]), (edges, x, y, s, d)
    assert decided > 1000


# --------------------------------------------------------------------------- what stays


def test_a_station_read_along_its_bypass_stays_mixed() -> None:
    """The arrangement reads the parts, so a station read along a bypass stays mixed (read as
    parallel, its pumps from S's part to D's, the one part, its shares would not add up to 1:
    RV1 carries some of the pumps' flow back), with no ways through the parts and every
    member's shutoff head added for the default range (90 m), the documented upper bound."""
    data = rs.bypass_parallel(20.0)
    project, built = _built(data)
    station = find_station(project, built, ["P1", "P2"])
    assert station.oriented
    assert station.arrangement == "mixed"
    assert station.ways == ()
    assert pump_groups.default_head_max(built, station) == pytest.approx(2 * rs.SHUTOFF, rel=1e-15)
    gc = _curve(data, ["P1", "P2"], points=5)
    assert gc.duty is not None
    assert all(m.share is None and m.route_head_loss is None for m in gc.duty.members)


def _prv(cid: str) -> dict[str, Any]:
    return {
        "type": "valve",
        "valveType": "prv",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "setpoint": 2.0e5,
        "status": "active",
        "ports": [{"id": p, "nominalSize": 0.1} for p in ("inlet", "outlet")],
    }


def test_a_reversal_read_along_a_bypass_is_listed_before_a_pressure_control() -> None:
    """An active PRV inside the station beside a reversal read along the bypass: both refuse
    the group curve, the reversal first; the group system curve (``pressure_controls`` False)
    is refused for the reversal alone."""
    data = rs.bypass_parallel(20.0)
    bs.split(data, "L6", _prv("V1"), "inlet", "outlet")
    data = bs.reverse_pump(data, "P2")
    assert _refusal(data, ["P1", "P2"]) == [
        ("MEMBERS_OPPOSED", ["P1", "P2"]),
        ("PRESSURE_CONTROL_INSIDE", ["V1"]),
    ]
    assert _refusal(data, ["P1", "P2"], pressure_controls=False) == [
        ("MEMBERS_OPPOSED", ["P1", "P2"])
    ]


def test_a_lift_reads_the_parts_only() -> None:
    """``_why_not``'s lifts read the parts only (D21, B1): CS-5's two pumps with P2 piped
    backwards and an assigned flow drawn from the suction header between them. Lifting the flow
    leaves the bypass station, which explains the refusal, ASSIGNED_FLOW_INSIDE, though its
    members, read along the bypass, face each other; no reversal is listed beside it (an active
    PRV inside would be). Without the flow the station is refused for the reversal."""
    data = bs.headers(2, "relief", ("P2",))
    assert _refusal(data, ["P1", "P2"]) == [("MEMBERS_OPPOSED", ["P1", "P2"])]
    bs.split(data, "LS1", tee("TA"), "run_inlet", "run_outlet")
    data["components"].append(assigned_flow("A1", 0.001))
    data["connections"].append(
        connection("LA", ("TA", "branch"), ("A1", "port_1"), length=1.0, diameter=rs.D_MAIN)
    )
    assert _refusal(data, ["P1", "P2"]) == [("ASSIGNED_FLOW_INSIDE", ["A1"])]


def test_the_largest_station_a_project_allows_is_read() -> None:
    """A 2 × 494-tee ladder in the bypass (999 components, P0 about 4,000 vertices): one bead
    far from the pumps' ends, so the station is read (the reading is linear; no timing
    asserted)."""
    data = ladder_bypass(494)
    assert len(data["components"]) <= 1000
    station = _station(data, ["P1", "P2"])
    assert station.oriented
    assert station.bypass
    assert _ports(station) == (SUCTION, DELIVERY)
