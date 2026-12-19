"""Every component a not-converged solve's report lists is named in its message (proposal
solver-limits.md §3 D1).

``ConvergenceReport.oscillating_components`` holds the controls and branches the message names as
the cause, at every exit of the outer loop that fills it (``status._outer_loop``'s ``finish``): a
cycle of statuses, the outer cap, the rules returning to a state whose solve failed (a solve still
converging included), a retried open state that fails, fallbacks that return only to states already
solved, over-control, and a control alone feeding assigned flows. Only one of the 1.6.6 corpus's 278
reports with a list was an oscillation; the web lists the ids with the other names in the message,
under no cause of their own, so each must be in the message. /system-curve points and a pump group's
curves reuse the list (``componentIds``), and so must name each id in their message too. A guard:
it held on 1.6.6 as on 1.6.7 (280 of 280 ids in /solve and 7,002 of 7,002 in /system-curve points
of the corpus, measured by the design of D1)."""

import copy
import re
from collections.abc import Callable
from typing import Any

import pytest

from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services import pump_groups
from opensolve_pipe.services.pump_groups import group_curve, group_system_curve
from opensolve_pipe.services.solver import gga, solve_project, status
from opensolve_pipe.services.solver.branches import BranchSolution
from opensolve_pipe.services.solver.status import MAX_OUTER_ITERATIONS, Status

from .helpers import connection, make_project, reservoir
from .test_assigned_flow import fcv_feed
from .test_m3_solve import valve as m3_valve
from .test_outer_loop import check_line
from .test_pump_groups import _component, _parallel, _split, _with_flow_controlled_pump
from .test_speed_control import NO_CURVES, series_pumps
from .test_still_converging import prv_spool, prv_spool_cut_demand
from .test_system_curve_reasons import assigned_flow, points, project, pump, valve

Exit = Callable[[pytest.MonkeyPatch], tuple[str, list[str]]]


def named_in(message: str, cid: str) -> bool:
    """Whether the message names ``cid`` as a word of its own (quoted or in a bare list)."""
    return re.search(rf"(?<![\w-]){re.escape(cid)}(?![\w-])", message) is not None


def report(result: SolvedState) -> tuple[str, list[str]]:
    assert not result.converged
    return result.convergence.message, result.convergence.oscillating_components


def flip(old: Status, *args: Any) -> Status:
    """A check valve rule that closes an open valve and opens a closed one on every pass."""
    return Status.CLOSED if old is Status.OPEN else Status.OPEN


def cycle(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    monkeypatch.setattr(status, "check_valve_status", flip)
    message, ids = report(solve_project(check_line()))
    assert "statuses oscillate between states already solved (components: V)" in message
    return message, ids


def retry(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    """The cycle above, with its member retried open (``_no_fixed_point``'s retry) and that
    solve failing: the loop ends on the cycle's words and ids, which it kept for that exit."""
    monkeypatch.setattr(status, "check_valve_status", flip)
    retried: list[str] = []
    real_solve = status.solve_gga

    def no_fixed_point(*args: Any) -> tuple[list[str], list[str]]:
        members = list(args[3])
        if retried:
            return [], []
        retried.extend(members)
        return [], members

    def solve(*args: Any, **kwargs: Any) -> gga.GgaResult:
        if retried:  # the retried open state: stopped before its first iteration
            return real_solve(*args, **{**kwargs, "max_iterations": 0})
        return real_solve(*args, **kwargs)

    monkeypatch.setattr(status, "_no_fixed_point", no_fixed_point)
    monkeypatch.setattr(status, "solve_gga", solve)
    message, ids = report(solve_project(check_line()))
    assert retried == ["V"]
    assert message.startswith("statuses oscillate between states already solved")
    return message, ids


def outer_cap(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    """A Crane tee whose K never settles (forced here, as in ``test_outer_loop``)."""
    real = status.branch_solution
    calls = {"n": 0}

    def drifting(*args: Any) -> BranchSolution:
        calls["n"] += 1
        solution = real(*args)
        return solution.with_k({p: k + 0.01 * calls["n"] for p, k in solution.k.items()}, 9.80665)

    monkeypatch.setattr(status, "branch_solution", drifting)
    tee = {
        "type": "branch",
        "branchType": "tee",
        "id": "T",
        "name": "T",
        "elevation": 0.0,
        "lossModel": "crane",
        "ports": [{"id": p, "nominalSize": 0.1} for p in ("run_inlet", "run_outlet", "branch")],
    }
    comps = [
        reservoir("R1", level=20.0),
        tee,
        reservoir("R2", level=10.0),
        reservoir("R3", level=12.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("T", "run_inlet")),
        connection("L2", ("T", "run_outlet"), ("R2", "port_1")),
        connection("L3", ("T", "branch"), ("R3", "port_1")),
    ]
    message, ids = report(solve_project(make_project(comps, conns)))
    assert f"still changing after {MAX_OUTER_ITERATIONS} outer iterations (last changed: T)" in (
        message
    )
    return message, ids


def returning_still_converging(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    message, ids = report(solve_project(prv_spool(0.3)))
    assert "the status and branch-loss updates lead back to this state (control valves: V)" in (
        message
    )
    return message, ids


def returning(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    message, ids = report(solve_project(prv_spool_cut_demand()))
    assert "keep returning to this state (control valves: V)" in message
    return message, ids


def only_states_solved(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    monkeypatch.setattr(status, "_open_bad_valves", lambda *args, **kwargs: (False, ["V"]))
    message, ids = report(solve_project(prv_spool(0.3)))
    assert "(V) only returns to states already solved" in message
    return message, ids


def over_controlled_in_series(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    message, ids = report(solve_project(series_pumps(20.0, 0.02, 0.02), NO_CURVES))
    assert "over-controlled" in message
    return message, ids


def over_controlled_assigned_flow(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    message, ids = report(fcv_feed(0.01, 0.01))
    assert "assigned-flow node(s) 'D1' fix the same flow" in message
    return message, ids


def alone_feeding_assigned_flow(monkeypatch: pytest.MonkeyPatch) -> tuple[str, list[str]]:
    message, ids = report(fcv_feed(0.01, 0.015))
    assert "FCV 'V1'" in message
    return message, ids


EXITS: dict[str, Exit] = {
    "cycle": cycle,
    "retry": retry,
    "outer-cap": outer_cap,
    "returning-still-converging": returning_still_converging,
    "returning": returning,
    "only-states-already-solved": only_states_solved,
    "over-controlled": over_controlled_in_series,
    "over-controlled-assigned-flow": over_controlled_assigned_flow,
    "alone-feeding-assigned-flow": alone_feeding_assigned_flow,
}


@pytest.mark.parametrize("exit_name", list(EXITS))
def test_every_listed_component_is_named_in_the_message(
    exit_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At each exit that fills the list, the list is not empty and every id in it is named in
    the message: the web shows them as the message's names (proposal solver-limits.md §3 D1)."""
    message, ids = EXITS[exit_name](monkeypatch)
    assert ids
    for cid in ids:
        assert named_in(message, cid), (cid, message)


def test_a_system_curve_point_names_its_components_in_its_message() -> None:
    """/system-curve: an FCV alone feeding an assigned flow larger than its setpoint, beside the
    pump (``test_system_curve_reasons``): each point not converged lists the FCV, named in its
    message."""
    comps = [
        reservoir("R1", level=20.0),
        pump(),
        reservoir("R2", level=10.0),
        reservoir("R3", level=20.0),
        valve("V1", "fcv", setpoint=0.005),
        assigned_flow("D1", 0.01),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0),
        connection("L2", ("PU", "discharge"), ("R2", "port_1"), length=10.0),
        connection("L3", ("R3", "port_1"), ("V1", "inlet"), length=10.0),
        connection("L4", ("V1", "outlet"), ("D1", "port_1"), length=10.0),
    ]
    for point in points(project(comps, conns), [0.0, 0.01]):
        assert point.reason is not None
        assert point.reason.code == "not_converged"
        assert point.reason.component_ids == ("V1",)
        for cid in point.reason.component_ids:
            assert named_in(point.message, cid), (cid, point.message)


def test_a_pump_group_names_its_components_in_its_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pump group's system curve: at the flow a flow-controlled pump P3 outside the station
    holds, the station's forced flow and P3 over-control each other, and the point lists P3 and
    the station's pumps, named in its message as 'P3, station PA+PB' (``test_pump_groups``). Its
    group curve: with a check valve in PA's leg whose rule flips on every pass (forced here),
    each point does not converge and lists that valve, named in its message (the case's own
    solve, which the curve needs converged, with the valve's real rule)."""
    data = _parallel()
    _with_flow_controlled_pump(data)
    curves = group_system_curve(
        Project.model_validate(data), ["PA", "PB"], flow_min=0.0, flow_max=0.08, num_points=3
    )
    [mid] = [p for p in curves.system_points if p.flow == 0.04]
    assert mid.reason == "not_converged"
    assert mid.component_ids == ["P3", "PA", "PB"]
    for cid in mid.component_ids:
        assert named_in(mid.message, cid), (cid, mid.message)

    data = _parallel()
    check = copy.deepcopy(m3_valve("CA", "check"))
    size = _component(data, "PA")["ports"][1]["nominalSize"]
    check["ports"] = [{**port, "nominalSize": size} for port in check["ports"]]
    _split(data, "LA2", check, "inlet", "outlet")
    rule, solve_point = status.check_valve_status, pump_groups._solve_point
    points_started: list[bool] = []

    def flip_on_the_points(old: Status, *args: Any) -> Status:
        """The real rule for the case's solve, which must converge for the curve; a flip on
        every pass once the curve's points are solved."""
        return flip(old) if points_started else rule(old, *args)

    def solving_a_point(*args: Any, **kwargs: Any) -> Any:
        points_started.append(True)
        return solve_point(*args, **kwargs)

    monkeypatch.setattr(status, "check_valve_status", flip_on_the_points)
    monkeypatch.setattr(pump_groups, "_solve_point", solving_a_point)
    group = group_curve(Project.model_validate(data), ["PA", "PB"], num_points=3)
    assert group.converged
    unsettled = [p for p in group.points if p.reason == "not_converged"]
    assert unsettled
    for point in unsettled:
        assert point.component_ids
        for cid in point.component_ids:
            assert named_in(point.message, cid), (cid, point.message)
