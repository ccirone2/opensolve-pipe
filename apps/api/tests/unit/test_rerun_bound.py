"""The per-request bound on the run again with bridge steps (proposal solver-limits.md §5 SB-1 and
§10 'Slice C', the slice's review F4, decided at the merge of slices A and C, and §10 'F4-F1: the
bound and the window'; method 1.6.7; CLAUDE.md D10, D14).

A solve that ends not converged on a singular Newton step on which a bridge step is available
runs again taking bridge steps (``status.run_outer_loop``, step 4). A request that solves many
times (a system curve's points, a pump group's curves, a goal seek's trials, /solve's own system
curves) ran again at every such solve: on a comb of 100 nearly closed gates behind one, where
every run again fails, /system-curve took 0.38 s on 1.6.6 and the whole 45 s budget on 1.6.7 as
slice C first built it, 25 or 26 of its 41 points not computed. Within one bound (an API request,
``workers.run_solve``; or, outside a request, one call of ``solve_project``, ``system_curve``,
``group_curve``, ``group_system_curve`` or ``goal_seek_case``: ``status.rerun_bound``), once the
runs again without a converged answer that stands outnumber those that converged by two (or one
ran out of the request's time budget), the later solves take none and their first run's answer
stands; a run again that converges stops none. A system curve's point below the floor or beyond
the limit, which no steady state carries, takes no run again at all; a solve with FCVs held open
at a limit point and a group system curve's first start at its duty run again wherever they fail
so and are not counted (F4-F1), a point's held-open solves only until one of them has failed so
once the bound has ended; and a group system curve's case and duty solves, which its pump's own
curve does not solve, are not counted either (the review of F4-F1, F-1 and F-2).

The networks are the review's (rev-C2/review-adversarial/exp4_syscurve.py, 'ideal af'): R1 (10 m)
-> the pump PU -> an ideal tee TA, its run to R2 (15 m), its branch through the gate V0 into a comb
of k ideal tees, each tee's branch a gate before a plug, the comb's run ending at AF (0.01 m³/s
out). With k = 0 every run again converges (V0 before an assigned flow, slice C's closed form);
with k = 10 or 100 at Cv 1e-9 every run again fails ('first_stands', bridges within bridges, with
either OpenBLAS kernel, measured), and every point and trial ends not converged as on 1.6.6; with
k = 2 at Cv 1e-6 each point's run again from its neighbour's answer fails and the one from the
initial state converges. And the merge of B-bounds' meeting networks: B-bounds' floors equal to the
limit (H2, ``_floor_at_the_limit``; the floor with an FCV on the suction line, ``_floor``) and a
floor below no limit, each beside a plugged gate (``helpers.beside_plugged_gate``), whose part
makes every first run meet a singular step.
"""

import itertools
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.api import GoalSeekRequest, SolveOptions
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.goal_seek import goal_seek_case
from opensolve_pipe.services.pump_groups import group_system_curve
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.budget import SolveDeadlineError
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.gga import BridgeSteps
from opensolve_pipe.services.solver.npsh import atmospheric_pressure
from opensolve_pipe.services.solver.system_curve import (
    SystemCurvePointResult,
    curve_flows,
    default_flow_max,
    system_curve,
    system_curve_points,
)
from tests.reference.case_format import connect, ideal_tee, pump_curve
from tests.reference.case_format import custom_fluid as case_fluid
from tests.reference.case_format import custom_pipe as case_pipe
from tests.reference.case_format import make_project as case_project
from tests.reference.case_format import pump as case_pump
from tests.reference.case_format import reservoir as case_reservoir

from .helpers import (
    assigned_flow,
    beside_failing_comb,
    beside_plugged_gate,
    connection,
    custom_fluid,
    custom_pipe,
    plug,
    project_dict,
    reservoir,
    tee,
)
from .test_singular_step import SINGULAR, bridge, valve
from .test_system_curve_closed_at_limit import _floor_at_the_limit
from .test_system_curve_limit_points import _floor

CURVE = {
    "id": "C1",
    "name": "test pump",
    "points": [
        {"flow": q, "head": h}
        for q, h in zip([0.0, 0.01, 0.02, 0.03], [32.0, 30.0, 25.0, 16.0], strict=True)
    ],
}


def _pipes(length: float = 10.0) -> list[dict[str, Any]]:
    return [custom_pipe(length, 0.1, 4.5e-5)]


def comb_dict(k: int, cv: float, end: str = "af") -> dict[str, Any]:
    """The review's comb (module docstring) as the API takes it, at Maximum iterations 1000; with
    ``end`` 'plug', a plug in place of the assigned flow (F4's plugged comb)."""
    pump = {
        "type": "pump",
        "id": "PU",
        "name": "PU",
        "elevation": 0.0,
        "curveId": "C1",
        "speed": 1.0,
        "status": "on",
        "ports": [{"id": "suction", "nominalSize": 0.1}, {"id": "discharge", "nominalSize": 0.1}],
    }
    comps = [reservoir("R1", level=10.0), pump, tee("TA"), reservoir("R2", level=15.0)]
    comps.append(valve("V0", cv))
    conns = [
        connection("L0", ("R1", "port_1"), ("PU", "suction"), pipes=_pipes()),
        connection("L1", ("PU", "discharge"), ("TA", "run_inlet"), pipes=_pipes()),
        connection("L2", ("TA", "run_outlet"), ("R2", "port_1"), pipes=_pipes()),
        connection("L3", ("TA", "branch"), ("V0", "inlet"), pipes=_pipes()),
    ]
    prev = ("V0", "outlet")
    for i in range(k):
        comps += [tee(f"T{i}"), valve(f"V{i + 1}", cv), plug(f"P{i}")]
        conns += [
            connection(f"M{i}", prev, (f"T{i}", "run_inlet"), pipes=_pipes()),
            connection(f"B{i}", (f"T{i}", "branch"), (f"V{i + 1}", "inlet"), pipes=_pipes(1.0)),
            connection(f"E{i}", (f"V{i + 1}", "outlet"), (f"P{i}", "port_1"), pipes=_pipes(1.0)),
        ]
        prev = (f"T{i}", "run_outlet")
    comps.append(assigned_flow("PE", 0.01) if end == "af" else plug("PE"))
    conns.append(connection("ME", prev, ("PE", "port_1"), pipes=_pipes()))
    return project_dict(
        comps,
        conns,
        fluid=custom_fluid(998.0, 1.0e-3),
        max_iterations=1000,
        pump_library=[CURVE],
    )


def comb(k: int, cv: float, end: str = "af") -> Project:
    return Project.model_validate(comb_dict(k, cv, end))


def as_body(project: Project) -> dict[str, Any]:
    return project.model_dump(mode="json", by_alias=True, exclude_none=True)


_addresses = itertools.count(1)


def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """``body`` posted to ``path`` from a client of its own address (the API's per-client limits
    never meet another test's), each a request of its own (``workers.run_solve``)."""
    client = TestClient(app, client=(f"198.51.124.{next(_addresses)}", 50000))
    response = client.post(f"/api/v1{path}", json=body)
    assert response.status_code == 200, response.text[:500]
    result: dict[str, Any] = response.json()
    return result


class Reruns:
    """The outcome of every run again of the solves that follow, in order
    (``status._bridge_rerun`` watched)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.outcomes: list[str | None] = []
        real = solver_status._bridge_rerun

        def watched(built: Any, first: Any, runs: Any) -> Any:
            outcome = real(built, first, runs)
            self.outcomes.append(outcome.bridge_rerun)
            return outcome

        monkeypatch.setattr(solver_status, "_bridge_rerun", watched)


def deadline_at(monkeypatch: pytest.MonkeyPatch, nth: int) -> None:
    """The ``nth`` run taking bridge steps (counted from 1) meets the request's deadline at once
    (``SolveDeadlineError`` from its outer loop, as ``test_bridge_steps`` makes it): its run again
    ends 'out_of_time', without a converged answer that stands, and nothing else changes."""
    real = solver_status._outer_loop
    taking = itertools.count(1)

    def loop(built: Any, **kwargs: Any) -> Any:
        if kwargs["bridges"].take and next(taking) == nth:
            raise SolveDeadlineError("the request's time budget of 45 s ran out")
        return real(built, **kwargs)

    monkeypatch.setattr(solver_status, "_outer_loop", loop)


def without_timestamp(state: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in state.items() if key != "timestamp"}


STILL_RUN = (
    r" but, at a point of a system curve's flow limit or floor, its solves with FCVs held open "
    r"until one of them has run again without a converged answer that stands, and a group system "
    r"curve's first start at its duty"
)
"""The solves that still run again once the bound has ended (``status.RerunRole`` 'finding';
the review of F4-F1, F-2: a point's held-open solves only until one fails so)."""
LEFT_OUT = (
    r"the run again with bridge steps \(method 1\.6\.7\) was left out of (\d+) of {}' solves, "
    r"each keeping its first run's answer: the request's runs again without a converged answer "
    r"that stands had come to outnumber those that converged by two, after which no solve of the "
    r"request runs again" + STILL_RUN + r" \(status\.rerun_bound\)"
)
"""The words of the pump trace's 'System curve:' note and the group's methods item (CLAUDE.md
D10), ``{}`` the solves' owners. "Without a converged answer that stands", not "did not
converge": a run again that converges and does not stand ('overflow', 'unresolved') counts
against the bound too (``test_a_bound_ended_by_a_converged_run_again_that_does_not_stand_says_so``).
"""
LEFT_OUT_OF_TRIALS = LEFT_OUT.replace(STILL_RUN, "")
"""The goal seek's words: its trials solve no system curve, so none of its solves still runs
again once the bound has ended, and the words name none (the review of F4-F1, RB-9)."""
LEFT_OUT_OF_TIME = LEFT_OUT.replace(
    r"the request's runs again without a converged answer that stands had come to outnumber "
    r"those that converged by two",
    r"a run again of the request ran out of its time budget",
)
"""The same words where a run again of the request reached its deadline ('out_of_time'), which
ends the bound at once (F4-F1: nothing after it can be computed in a real request)."""
LEFT_OUT_OF_A_CALL = LEFT_OUT.replace("request", "call")
"""The same words of a call outside a request (its bound of its own, F4-F1)."""
LEFT_OUT_OF_TIME_OF_A_CALL = LEFT_OUT_OF_TIME.replace("request", "call")
LEFT_OUT_OF_TRIALS_OF_A_CALL = LEFT_OUT_OF_TRIALS.replace("request", "call")


def within_d6(value: float, reference: float) -> bool:
    """Within D6's allowance of ``reference``: 0.5 % or 0.01 m, whichever is looser."""
    return abs(value - reference) <= max(0.005 * abs(reference), 0.01)


def unbounded_grid(project: Project, pump_id: str, n: int = 41) -> list[SystemCurvePointResult]:
    """``system_curve``'s grid as it is solved inside no bound on the run again (every solve that is
    due runs again): ``system_curve_points`` over the same flows, network, tolerances, atmosphere
    and search allowance (``status.search_allowance``), entered by nothing but this."""
    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    assert solver_status.current_rerun_bound() is None
    with solver_status.search_allowance(n):
        return system_curve_points(
            built,
            pump_id,
            curve_flows(0.0, default_flow_max(built, pump_id), n),
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            p_atm=atmospheric_pressure(project)[0],
        )


def api_point(point: SystemCurvePointResult) -> dict[str, Any]:
    """A point as /system-curve gives it, its reason's fields that the tests compare."""
    reason = point.reason
    return {
        "flow": point.flow,
        "head": point.head,
        "message": point.message,
        "reason": None if reason is None else reason.code,
        "componentIds": [] if reason is None else list(reason.component_ids),
        "openHead": None if reason is None else reason.open_head,
        "openHeadBound": None if reason is None else reason.open_head_bound,
    }


def compared(point: dict[str, Any]) -> dict[str, Any]:
    return {key: point[key] for key in api_point(SystemCurvePointResult(0.0, None, False, ""))}


# --------------------------------------------------------------------------- the review's comb


def test_two_failed_runs_again_end_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """The slice's review, F4: the comb of 100 nearly closed gates behind one (306 components, Cv
    1e-9, Maximum iterations 1000), its pump's /system-curve of 41 points. As slice C first built
    it, every point's solve ran again (about 2.8 s each with SkylakeX's OpenBLAS kernel, failing
    every time), and the request ran out of its 45 s budget with 25 or 26 points not computed
    (0.38 s on 1.6.6). F4 ran only the first failing point again; since F4-F1 the first failure is
    forgiven and the second ends the bound (failed runs again outnumbering converged ones by two):
    the others keep their first run's answer, and every point comes back with its reason, as on
    1.6.6, well within the budget."""
    reruns = Reruns(monkeypatch)
    body = {"project": comb_dict(100, 1.0e-9), "pumpId": "PU", "numPoints": 41}
    curve = post("/system-curve", body)
    points = curve["points"]
    assert len(points) == 41
    assert reruns.outcomes == ["first_stands"] * 2
    assert [p["reason"] for p in points] == ["not_converged"] * 41
    assert all(p["head"] is None for p in points)
    assert all(p["message"].startswith(f"not converged: {SINGULAR}") for p in points)


def test_a_bare_system_curve_is_bounded_as_a_request_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside a request each call has a bound of its own (``status.rerun_bound``, F4-F1): a bare
    ``system_curve`` on the comb of 10 gates runs again at its first two failing points and leaves
    its later three out, as /system-curve does with the same body, point for point. Slice C and F4
    ran a bare curve again at every failing point: fuzzaf_20279's corpus dump took 13.9 s (44 runs
    again, every answer the same) where the app took 1.75 s for PU4 (docs/proposals/solver-limits.md
    §7, 'Outside a request')."""
    assert solver_status.current_rerun_bound() is None
    project = comb(10, 1.0e-9)
    reruns = Reruns(monkeypatch)
    curve = system_curve(project, "PU", num_points=5)
    assert solver_status.current_rerun_bound() is None
    assert [p.reason.code if p.reason else None for p in curve.points] == ["not_converged"] * 5
    assert reruns.outcomes == ["first_stands"] * 2
    reruns.outcomes.clear()
    api = post("/system-curve", {"project": as_body(project), "pumpId": "PU", "numPoints": 5})
    assert reruns.outcomes == ["first_stands"] * 2
    assert [compared(p) for p in api["points"]] == [api_point(p) for p in curve.points]


def test_a_request_whose_runs_again_converge_keeps_running_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run again that converges stops none: on the comb of no tees (V0 at Cv 1e-6 before the
    assigned flow) every point's first run fails and its run again converges, and the request's
    curve is the bare call's, point for point."""
    project = comb(0, 1.0e-6)
    reruns = Reruns(monkeypatch)
    bare = system_curve(project, "PU", num_points=5)
    assert reruns.outcomes == ["converged"] * 5
    reruns.outcomes.clear()
    curve = post("/system-curve", {"project": as_body(project), "pumpId": "PU", "numPoints": 5})
    assert reruns.outcomes == ["converged"] * 5
    assert all(p["head"] is not None for p in curve["points"])
    assert [(p["flow"], p["head"]) for p in curve["points"]] == [
        (p.flow, p.head) for p in bare.points
    ]


def test_a_single_solve_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """/solve's own solve is the first of its request: it runs again as a bare solve does, and its
    answer is the bare solve's (a guard)."""
    project = comb(10, 1.0e-9)
    reruns = Reruns(monkeypatch)
    bare = solve_project(project)
    assert not bare.converged
    assert reruns.outcomes == ["first_stands"]
    reruns.outcomes.clear()
    body = {"project": as_body(project), "options": {"includeSystemCurve": False}}
    response = post("/solve", body)
    assert reruns.outcomes == ["first_stands"]
    assert without_timestamp(response["solvedState"]) == without_timestamp(
        bare.model_dump(mode="json", by_alias=True)
    )


def test_each_request_has_a_bound_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bound is the request's (``workers.run_solve``): a run again that failed in one request
    leaves the next request's solves free to run again."""
    reruns = Reruns(monkeypatch)
    body = {"project": comb_dict(10, 1.0e-9), "options": {"includeSystemCurve": False}}
    post("/solve", body)
    post("/solve", body)
    assert reruns.outcomes == ["first_stands", "first_stands"]


# --------------------------------------------------------------------------- goal seek, scenarios


GOAL_SEEK = {
    "variables": [
        {
            "kind": "component",
            "componentId": "R2",
            "field": "liquidLevel",
            "lower": 12.0,
            "upper": 18.0,
        }
    ],
    "goals": [{"quantity": "pump_flow", "elementId": "PU", "target": 0.01}],
}
"""A goal seek on the comb of 10 gates: R2's level for PU's flow (every trial fails)."""


def test_a_goal_seeks_trials_stop_running_again_after_two_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every trial of a goal seek is a solve of the request: on the comb of 10 gates every trial
    fails, so only the first two run again (F4 ran the first; F4-F1 forgives one failure); the
    others keep their first run's answer, and the goal seek's methods section says how many of its
    evaluations' solves took no run again, and why (CLAUDE.md D10)."""
    reruns = Reruns(monkeypatch)
    result = post("/goal-seek", {"project": comb_dict(10, 1.0e-9), **GOAL_SEEK})["result"]
    evaluations = result["evaluations"]
    assert len(evaluations) > 2
    assert [e["outcome"] for e in evaluations] == ["not_converged"] * len(evaluations)
    assert reruns.outcomes == ["first_stands"] * 2
    [item] = [i for i in result["methods"]["items"] if "run again with bridge steps" in i]
    words = LEFT_OUT_OF_TRIALS.format("the evaluations") + r"\."
    found = re.fullmatch(words, item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) == len(evaluations) - 2


def test_a_bare_goal_seek_is_bounded_as_a_request_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside a request ``goal_seek_case`` has a bound of its own (F4-F1), so a bare goal seek
    (``goal_seek_check``, scripts) runs its trials again as /goal-seek does, and says so in the
    call's words; F4 ran every failing trial of a bare goal seek again."""
    reruns = Reruns(monkeypatch)
    request = GoalSeekRequest.model_validate({"project": comb_dict(10, 1.0e-9), **GOAL_SEEK})
    result = goal_seek_case(request).result
    assert solver_status.current_rerun_bound() is None
    evaluations = result.evaluations
    assert len(evaluations) > 2
    assert reruns.outcomes == ["first_stands"] * 2
    [item] = [i for i in result.methods.items if "run again with bridge steps" in i]
    words = LEFT_OUT_OF_TRIALS_OF_A_CALL.format("the evaluations") + r"\."
    found = re.fullmatch(words, item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) == len(evaluations) - 2


def test_a_goal_seeks_trials_keep_running_again_where_they_converge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A goal seek whose every trial converges on its run again (a nearly closed valve, Cv 1e-6,
    before the assigned flow it varies) runs again at every trial, and says nothing of the bound."""
    reruns = Reruns(monkeypatch)
    body = {
        "project": as_body(bridge(1.0e-6)),
        "variables": [
            {
                "kind": "component",
                "componentId": "AF1",
                "field": "flow",
                "lower": 0.005,
                "upper": 0.02,
            }
        ],
        "goals": [{"quantity": "link_head_loss", "elementId": "L2", "target": 0.1}],
    }
    result = post("/goal-seek", body)["result"]
    evaluations = result["evaluations"]
    assert [e["outcome"] for e in evaluations] == ["usable"] * len(evaluations)
    assert reruns.outcomes == ["converged"] * len(evaluations)
    assert not [i for i in result["methods"]["items"] if "run again with bridge steps" in i]


def test_a_scenario_cases_system_curve_runs_again_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    """A scenario case's system curve is one request too: on the comb of 10 gates with R2 lowered
    by a scenario, only its first two failing points run again (F4-F1: the second failure ends the
    bound); its /solve, one solve, runs again as a bare solve does."""
    data = comb_dict(10, 1.0e-9)
    data["scenarios"] = [
        {
            "id": "S1",
            "name": "Low tank",
            "overrides": [
                {"kind": "component", "componentId": "R2", "field": "liquidLevel", "value": 12.0}
            ],
        }
    ]
    reruns = Reruns(monkeypatch)
    body = {"project": data, "pumpId": "PU", "numPoints": 5, "scenarioId": "S1"}
    curve = post("/system-curve", body)
    assert curve["scenario"]["id"] == "S1"
    assert [p["reason"] for p in curve["points"]] == ["not_converged"] * 5
    assert reruns.outcomes == ["first_stands"] * 2
    reruns.outcomes.clear()
    state = post(
        "/solve",
        {"project": data, "scenarioId": "S1", "options": {"includeSystemCurve": False}},
    )["solvedState"]
    assert not state["converged"]
    assert reruns.outcomes == ["first_stands"]


# --------------------------------------------------------------------------- words (CLAUDE.md D10)


def test_the_solves_trace_says_where_its_curves_runs_again_were_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/solve's own system curves are solves of its request. On the comb of no tees the solve
    converges on its run again, and so does every point's; with the first point's run again cut
    short ('out_of_time', ``deadline_at``), its other start and every later point's solves take
    none, keep their first run's answer (no head), and the pump's 'System curve:' note says how
    many of its points' solves took none, and why: a run again cut by the deadline ends the bound
    at once (F4-F1; in a real request nothing after it could be computed)."""
    project = comb(0, 1.0e-6)
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 2)  # the solve's own run again is the first
    body = {"project": as_body(project), "options": {"systemCurvePoints": 5}}
    state = post("/solve", body)["solvedState"]
    assert state["converged"]
    assert reruns.outcomes == ["converged", "out_of_time"]
    assert state["pumpResults"]["PU"]["systemCurve"] == []
    [note] = [n for n in state["trace"]["elements"]["PU"]["notes"] if n.startswith("System curve:")]
    found = re.search("; " + LEFT_OUT_OF_TIME.format("its points") + r"\.$", note)
    assert found is not None, note
    assert int(found.group(1)) == 9  # the first point's second start, both of each other's
    assert "0 of 5 flows" in note


def test_a_bare_solves_curves_say_so_where_its_runs_again_were_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a request ``solve_project`` has a bound of its own (F4-F1): the same faked deadline
    in a bare solve's first curve point leaves the later solves out as /solve does, and the note
    says so in the call's words. F4 set no bound there, so every later point ran again."""
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 2)  # the solve's own run again is the first
    state = solve_project(comb(0, 1.0e-6), SolveOptions(system_curve_points=5))
    assert solver_status.current_rerun_bound() is None
    assert state.converged
    assert reruns.outcomes == ["converged", "out_of_time"]
    assert state.pump_results["PU"].system_curve == []
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("System curve:")]
    found = re.search("; " + LEFT_OUT_OF_TIME_OF_A_CALL.format("its points") + r"\.$", note)
    assert found is not None, note
    assert int(found.group(1)) == 9


def test_a_bare_solves_curves_say_nothing_of_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside a request, where every run again converges, the bare solve's own bound (F4-F1)
    never ends: the curves' points run again at every failing solve, as /solve's do, and the note
    says nothing of the bound."""
    reruns = Reruns(monkeypatch)
    state = solve_project(comb(0, 1.0e-6), SolveOptions(system_curve_points=5))
    assert reruns.outcomes == ["converged"] * 6
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("System curve:")]
    assert "run again" not in note
    assert len(state.pump_results["PU"].system_curve or []) == 5


def test_a_pump_groups_curve_says_where_its_runs_again_were_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pump group's curves are solves of its request: the comb's pump alone is a station, its
    case and its duty's point converge on their runs again, and with the first grid point's run
    again cut short the group's methods section says how many of the curve's points' solves took
    none, and why. (The case's and the duty's solves count for nothing in the bound, so that the
    grid starts from the bound its pump's own curve starts from: the review of F4-F1, F-1; as
    F4-F1 was first built the duty's run again, cut short, ended it.)"""
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 3)  # the case's and the duty's own runs again are the first two
    body = {
        "project": comb_dict(0, 1.0e-6),
        "pumpIds": ["PU"],
        "curve": "system",
        "flowMax": 0.03,
        "numPoints": 5,
    }
    curve = post("/pump-group-curve", body)
    assert curve["converged"]
    assert reruns.outcomes == ["converged", "converged", "out_of_time"]
    [item] = [i for i in curve["methods"]["items"] if "run again with bridge steps" in i]
    words = LEFT_OUT_OF_TIME.format("the curve's points") + r"\."
    found = re.fullmatch(words, item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) > 0


def test_a_bare_group_system_curve_is_bounded_as_a_request_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a request ``group_system_curve`` has a bound of its own (F4-F1): with the same
    faked deadline its later points' solves take no run again, as /pump-group-curve's do, and its
    methods section says so in the call's words. F4 set no bound there."""
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 3)  # the case's and the duty's own runs again are the first two
    curve = group_system_curve(comb(0, 1.0e-6), ["PU"], flow_max=0.03, num_points=5)
    assert solver_status.current_rerun_bound() is None
    assert curve.converged
    assert reruns.outcomes == ["converged", "converged", "out_of_time"]
    [item] = [i for i in curve.methods.items if "run again with bridge steps" in i]
    words = LEFT_OUT_OF_TIME_OF_A_CALL.format("the curve's points") + r"\."
    found = re.fullmatch(words, item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) > 0


def test_a_group_curve_s_left_out_words_name_no_solve_it_does_not_make() -> None:
    """CLAUDE.md D10: the bound's words name the solves that still run again once it has ended
    only where the curve can hold them (``status.rerun_bound_reason``'s ``curves``). A pump
    group's group curve (``curve`` 'group') solves its case and its rises: no point of a system
    curve's flow limit or floor and no group system curve's first start, so its methods item
    names neither, as a goal seek's does (RB-9), while its group system curve's names both (F4-F1
    integ [0]; the records review of the solver limits, R-10.1: as built through b5aa17d both
    curves' items named them). Words only: ``methods_section`` with an ended bound."""
    from opensolve_pipe.services.pump_groups import _case, methods_section

    case = _case(comb(0, 1.0e-6), ["PU"], pressure_controls=True)
    bound = solver_status.RerunBound("request")
    bound.count("its_reason")
    bound.count("first_stands")
    assert bound.ended == "first_stands"  # two failures, none converged

    def item(curve: Any) -> str:
        section = methods_section(
            case.built, case.station, case.duty, None, None, curve=curve, reruns=(bound, 3)
        )
        [words] = [i for i in section.items if "run again with bridge steps" in i]
        return words[0].lower() + words[1:]

    group = item("group")
    assert re.fullmatch(LEFT_OUT_OF_TRIALS.format("the curve's points") + r"\.", group), group
    system = item("system")
    assert re.fullmatch(LEFT_OUT.format("the curve's points") + r"\.", system), system


METHODS_LEFT_OUT = (
    "Its first run did not converge and met a singular Newton step on which a bridge step was "
    "available; it was not run again taking bridge steps: this request's runs again without a "
    "converged answer that stands had come to outnumber those that converged by two, after which "
    "no solve of the request runs again but, at a point of a system curve's flow limit or floor, "
    "its solves with FCVs held open until one of them has run again without a converged answer "
    "that stands, and a group system curve's first start at its duty (status.rerun_bound), and "
    "the first run's answer stands as it was."
)
"""The methods item of a solve the bound left out (``methods._bridge_items``, CLAUDE.md D10)."""


def test_a_solve_left_out_says_so_in_its_methods_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inside a bound whose runs again without a converged answer that stands outnumber those
    that converged by two, a solve that would run again keeps its first run's answer, message and
    counts (``run_outer_loop`` with bridge steps not taken), and its methods item says why it was
    not run again (CLAUDE.md D10). A converged run again leaves the bound open, and so do failed
    ones until they outnumber the converged ones by two (F4-F1; F4 ended it at the first)."""
    project = comb(10, 1.0e-9)
    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    first = solver_status.run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        bridges=BridgeSteps(take=False),
    )
    reruns = Reruns(monkeypatch)
    with solver_status.rerun_bound() as bound:
        assert solve_project(bridge(1.0e-6)).converged
        assert bound.ended is None
        assert bound.left_out == 0
        ran = solve_project(project)
        assert bound.ended is None  # one failed, one converged
        assert solve_project(project).convergence.message == ran.convergence.message
        assert bound.ended is None  # two failed, one converged: not yet by two
        assert solve_project(project).convergence.message == ran.convergence.message
        assert bound.ended == "first_stands"  # three failed, one converged
        assert bound.left_out == 0
        left = solve_project(project)
        assert bound.left_out == 1
    assert reruns.outcomes == ["converged", "first_stands", "first_stands", "first_stands"]
    assert left.convergence.message == ran.convergence.message == first.message
    assert (left.convergence.inner_iterations, left.convergence.outer_iterations) == (
        first.inner_iterations,
        first.outer_iterations,
    )
    assert ran.convergence.inner_iterations > first.inner_iterations
    items = [i for s in left.trace.methods.sections for i in s.items if "bridge step" in i]
    assert items[-1].endswith(METHODS_LEFT_OUT), items


def test_a_bound_ended_by_a_converged_run_again_that_does_not_stand_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge's integrator: a run again that converges but does not stand counts against the
    bound as a failed one does (``RerunBound``: any outcome but 'converged'). The slice's review's
    F3 network (``test_bridge_steps.huge_valve``: V1 at c = 1e306 s²/m⁵ before 1 m³/s out) runs
    again to a converged answer whose pressures overflow ('overflow'), the first run's answer
    standing; at the second such run again the bound ends (F4-F1: two outnumber none by two), a
    later solve of the same bound takes no run again, and its methods item says that the runs
    again without a converged answer that stands came to outnumber those that converged, not that
    they did not converge, which is false here (CLAUDE.md D10). The trace note's and the groups'
    and the goal seek's words (``status.rerun_bound_words``) say the same."""
    from .test_bridge_steps import huge_valve

    project = huge_valve(1.0e306, 1.0)
    reruns = Reruns(monkeypatch)
    with solver_status.rerun_bound() as bound:
        ran = solve_project(project)
        assert bound.ended is None
        assert solve_project(project).convergence.message == ran.convergence.message
        assert bound.ended == "overflow"  # converged, its pressures not finite numbers
        left = solve_project(project)
        assert bound.left_out == 1
    assert reruns.outcomes == ["overflow"] * 2
    assert not ran.converged
    assert left.convergence.message == ran.convergence.message
    item = [i for s in left.trace.methods.sections for i in s.items if "bridge step" in i][-1]
    assert (
        "it was not run again taking bridge steps: this request's runs again without a converged "
        "answer that stands had come to outnumber those that converged by two, after which no "
        "solve of the request runs again but, at a point of a system curve's flow limit or floor, "
        "its solves with FCVs held open until one of them has run again without a converged "
        "answer that stands, and a group system curve's first start at its duty "
        "(status.rerun_bound)"
    ) in item, item
    assert "ran again and did not converge" not in item
    words = solver_status.rerun_bound_words(bound, 1, "its points")
    assert re.fullmatch(LEFT_OUT.format("its points"), words) is not None, words
    assert "did not converge" not in words


def test_a_bound_entered_inside_another_is_the_outer_one() -> None:
    """A request's work entered again inside it (``rerun_bound`` nested) shares the request's
    bound, so one request is bounded once; outside any, none is set."""
    with solver_status.rerun_bound() as outer, solver_status.rerun_bound() as inner:
        assert inner is outer
        assert solver_status.current_rerun_bound() is outer
    assert solver_status.current_rerun_bound() is None


# ---------------------------------------- the window, the held-open states, the finer bound (F4-F1)


def test_a_point_outside_the_window_takes_no_run_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A system curve's point below the floor or beyond the flow limit carries no steady state
    (B-bounds' least cuts, docs/proposals/solver-limits.md §6.2), its message is the refusal, and
    its solve takes no run again with bridge steps (F4-F1: of the 10,643 such runs again in the
    bare runs of the merge of B-bounds' 167 meeting networks, 5,322 with SkylakeX's OpenBLAS
    kernel and 5,321 with Haswell's, none converged). H2 (a floor equal
    to the limit, 0.02 m³/s) beside a plugged gate, whose part makes every first run meet a
    singular step: all 41 of its grid points lie below the floor or beyond the limit; bare, F4 ran
    each of them again (41 failed runs again before the limit point's own, 42 in all); now only
    the limit point's own solve runs again, and converges. The curve is the network's without the
    plug: the same refusals, and the limit point 'both', any head holding, within D6."""
    plain = system_curve(_floor_at_the_limit(), "PU")
    reruns = Reruns(monkeypatch)
    curve = system_curve(beside_plugged_gate(_floor_at_the_limit()), "PU")
    assert reruns.outcomes == ["converged"]  # the limit point's own
    codes = [p.reason.code if p.reason else None for p in curve.points]
    assert set(codes) == {"below_floor", "beyond_limit"}
    assert [(p.flow, p.message, p.reason) for p in curve.points] == [
        (p.flow, p.message, p.reason) for p in plain.points
    ]
    [limit] = curve.limit_points
    [alone] = plain.limit_points
    assert limit.reason is not None
    assert alone.reason is not None
    assert (limit.flow, limit.head, limit.reason.code, limit.reason.open_head_bound) == (
        0.02,
        None,
        "valve_at_switch",
        "both",
    )
    assert limit.reason.component_ids == alone.reason.component_ids == ("CVa", "V1")
    assert limit.reason.open_head is not None
    assert alone.reason.open_head is not None
    assert within_d6(limit.reason.open_head, alone.reason.open_head)


def test_a_point_below_the_floor_does_not_end_the_request_s_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge of B-bounds' record (docs/proposals/solver-limits.md §7, F4-F1): through the app,
    H2 beside a plugged gate kept its limit point 'not converged', where the bare curve gives
    'both': the q = 0 point, below the floor, was the request's first solve, its run again failed
    ('its_reason') and ended F4's bound, and the limit point, solved alone after the grid, was
    left out. Its point now takes no run again, and the limit point is the bare call's, 'both'
    (45 of the 59 plugged meeting networks so, with either OpenBLAS kernel)."""
    project = beside_plugged_gate(_floor_at_the_limit())
    [bare] = system_curve(project, "PU").limit_points
    reruns = Reruns(monkeypatch)
    curve = post("/system-curve", {"project": as_body(project), "pumpId": "PU"})
    assert reruns.outcomes == ["converged"]
    [limit] = curve["limitPoints"]
    assert compared(limit) == api_point(bare)
    assert (limit["reason"], limit["openHeadBound"], limit["componentIds"]) == (
        "valve_at_switch",
        "both",
        ["CVa", "V1"],
    )


def floor_line(plugged: bool = True) -> Project:
    """A floor below no limit: R1 (10 m) -> PU -> ideal tee T1; T1's branch to D1 (0.01 m³/s
    out); T1's run through the check valve CR into R2 (15 m), so only the pump feeds D1 (a floor
    of 0.01 m³/s, and no limit); 10 m pipes; with ``plugged``, beside a plugged gate."""
    check = {
        "type": "valve",
        "valveType": "check",
        "id": "CR",
        "name": "CR",
        "elevation": 0.0,
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
    }
    pump = comb_dict(0, 1.0)["components"][1]
    components = [
        reservoir("R1", level=10.0),
        pump,
        tee("T1"),
        assigned_flow("D1", 0.01),
        check,
        reservoir("R2", level=15.0),
    ]
    connections = [
        connection("L0", ("R1", "port_1"), ("PU", "suction"), pipes=_pipes()),
        connection("L1", ("PU", "discharge"), ("T1", "run_inlet"), pipes=_pipes()),
        connection("L2", ("T1", "run_outlet"), ("CR", "inlet"), pipes=_pipes()),
        connection("L3", ("CR", "outlet"), ("R2", "port_1"), pipes=_pipes()),
        connection("L4", ("T1", "branch"), ("D1", "port_1"), pipes=_pipes()),
    ]
    data = project_dict(
        components, connections, fluid=custom_fluid(998.0, 1.0e-3), pump_library=[CURVE]
    )
    project = Project.model_validate(data)
    return beside_plugged_gate(project) if plugged else project


def test_a_curve_beyond_a_floor_keeps_running_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A floor below no limit beside a plugged gate: the 12 grid points below the floor (0 to
    0.0099 m³/s) come first; under F4 the q = 0 point's run again failed and ended the bound, and
    every later point's first run, which meets the gate, was left out: /system-curve had no head
    at all, the floor point 'not converged', and /solve's note "left out of 11 of its points'
    solves". Now the points below the floor take no run again, and every point from the floor up
    runs again and converges: the curve is the bare call's, point for point, and the network's
    without the plug within D6 (29 heads from 0.0108 m³/s, the floor point 'upper' from CR)."""
    project = floor_line()
    plain = system_curve(floor_line(plugged=False), "PU")
    bare = system_curve(project, "PU")
    curve = post("/system-curve", {"project": as_body(project), "pumpId": "PU"})
    assert [compared(p) for p in curve["points"]] == [api_point(p) for p in bare.points]
    assert [compared(p) for p in curve["limitPoints"]] == [api_point(p) for p in bare.limit_points]
    heads = [(p["flow"], p["head"]) for p in curve["points"] if p["head"] is not None]
    assert len(heads) == 29
    assert heads[0][0] == pytest.approx(0.0108)
    assert [p.flow for p in plain.points if p.head is not None] == [q for q, _ in heads]
    assert all(
        within_d6(h, p.head)
        for (_, h), p in zip(heads, [p for p in plain.points if p.head], strict=True)
    )
    [floor] = curve["limitPoints"]
    [alone] = plain.limit_points
    assert (floor["flow"], floor["reason"], floor["openHeadBound"], floor["componentIds"]) == (
        0.01,
        "valve_at_switch",
        "upper",
        ["CR"],
    )
    assert alone.reason is not None
    assert alone.reason.open_head is not None
    assert within_d6(floor["openHead"], alone.reason.open_head)
    state = post("/solve", {"project": as_body(project)})["solvedState"]
    [note] = [n for n in state["trace"]["elements"]["PU"]["notes"] if n.startswith("System curve:")]
    assert "29 of 41 flows" in note
    assert "run again" not in note


def test_a_held_open_state_runs_again_after_its_point_s_own_run_again_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A solve with FCVs held open (``system_curve._held_solve``) is read for a finding, never as
    the next point's start, so it runs again wherever it fails so, whatever the request's other
    runs again did, and is not counted (F4-F1; once the bound has ended, only until one of its
    point's held-open solves has failed so). The floor network with an FCV of 0.015 m³/s on
    the suction line (the limit, equal to the floor) beside a plugged gate: through the app the
    limit point's own solve and its open start run again and fail ('its_reason', 'first_stands':
    the bound ends there), and the state with V1 and VS held open runs again, converges and shows
    'both', as the bare call does; F4 and the window alone left it out, 'not converged'."""
    project = beside_plugged_gate(_floor(suction_fcv=0.015))
    [bare] = system_curve(project, "PU").limit_points
    reruns = Reruns(monkeypatch)
    curve = post("/system-curve", {"project": as_body(project), "pumpId": "PU"})
    assert reruns.outcomes == ["its_reason", "first_stands", "converged"]
    [limit] = curve["limitPoints"]
    assert compared(limit) == api_point(bare)
    assert (limit["reason"], limit["openHeadBound"], limit["componentIds"]) == (
        "valve_at_switch",
        "both",
        ["V1", "VS"],
    )


def drooping_pair() -> Project:
    """Slice A's family network ``par_ideal_drooping_drooping_s1.0_off0``: R1 (2 m) -> ideal tee
    T1, its run to PA and its branch to PB (each on the drooping curve 30, 31, 28 and 20 m at 0 to
    0.03 m³/s), into ideal tee T2 and on to R2 (32 m); pipes of 10 m and 20 m (the last), 0.1 m."""

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [case_pipe(0.1, length, 4.5e-5)])

    drooping = tuple(zip((0.0, 0.01, 0.02, 0.03), (30.0, 31.0, 28.0, 20.0), strict=True))
    components = [
        case_reservoir("R1", 0.0, 2.0, nominal_size=0.1),
        ideal_tee("T1", 0.0, nominal_size=0.1),
        case_pump("PA", 0.0, "CA", speed=1.0, nominal_size=0.1),
        case_pump("PB", 0.0, "CB", speed=1.0, nominal_size=0.1),
        ideal_tee("T2", 0.0, nominal_size=0.1),
        case_reservoir("R2", 0.0, 32.0, nominal_size=0.1),
    ]
    connections = [
        pipe("L1", "R1:port_1", "T1:run_inlet", 10.0),
        pipe("L2", "T1:run_outlet", "PA:suction", 10.0),
        pipe("L3", "T1:branch", "PB:suction", 10.0),
        pipe("L4", "PA:discharge", "T2:run_inlet", 10.0),
        pipe("L5", "PB:discharge", "T2:branch", 10.0),
        pipe("L6", "T2:run_outlet", "R2:port_1", 20.0),
    ]
    return case_project(
        "parallel",
        "parallel",
        case_fluid("t", 998.0, 1e-3),
        components,
        connections,
        pump_library=[pump_curve("CA", drooping), pump_curve("CB", drooping)],
    )


@pytest.mark.parametrize(
    ("name", "project", "pump_id", "heads"),
    [
        ("the comb of 2 gates at Cv 1e-6", comb(2, 1.0e-6), "PU", 41),
        ("a drooping pair beside a plugged gate", beside_plugged_gate(drooping_pair()), "PA", 40),
    ],
)
def test_one_failed_run_again_does_not_end_the_bound(
    name: str, project: Project, pump_id: str, heads: int
) -> None:
    """F4-F1: the bound ends only once a request's runs again without a converged answer that
    stands outnumber those that converged by two. The first failure is forgiven: a request's
    first failing run again is most often its q = 0 point's, after which the next one converges
    and carries the curve. The comb of 2 gates: each point's run again from its neighbour's answer
    fails and the one from the initial state converges (F4 kept 1 head with SkylakeX's OpenBLAS
    kernel, 3 with Haswell's); slice A's drooping pair beside a plugged gate: the q = 0 point's run
    again is decided within round-off ('unresolved'), the next converges and every later point
    converges from its neighbour (F4 kept none). Every point is the one the unbounded grid gives,
    each running again wherever it is due."""
    expected = unbounded_grid(project, pump_id)
    curve = post("/system-curve", {"project": as_body(project), "pumpId": pump_id})
    assert [compared(p) for p in curve["points"]] == [api_point(p) for p in expected], name
    assert sum(p["head"] is not None for p in curve["points"]) == heads


# ----------------------------------------------------- the review of F4-F1: F-1, F-2 and RB-4 (fix)


def test_a_station_of_one_pump_gives_its_pump_s_curve_inside_the_bound() -> None:
    """CLAUDE.md D21: a station of one pump gives its pump's /system-curve bit for bit at every
    flow of the grid but the duty's own. The group system curve solves its case and its duty's
    point before its grid, which the pump's own curve does not: as F4-F1 was first built they
    counted in the bound, and on F4's comb of 20 gates at Cv 1e-5 before a plug the case's run
    again converged, so that the group's grid kept running again where the pump's own curve,
    starting with two failures, had ended its bound: 9 of 11 points apart with either OpenBLAS
    kernel, bare (``pump_group_check``'s (t3)) and through the app (the review of F4-F1, F-1).
    They count for nothing since its fix ('aside', ``status.RerunRole``), so the grid starts from
    the bound the pump's own curve starts from."""
    from tests.differential.pump_group_check import one_member_problems

    project = comb(20, 1.0e-5, "plug")
    top = default_flow_max(build_network(project, fluid_properties(project.fluid)), "PU")
    group = group_system_curve(project, ["PU"], flow_min=0.0, flow_max=top, num_points=11)
    own = system_curve(project, "PU", flow_min=0.0, flow_max=top, num_points=11)
    assert one_member_problems("PU", group, own).problems == []
    shared = {"project": as_body(project), "flowMin": 0.0, "flowMax": top, "numPoints": 11}
    station = post("/pump-group-curve", {**shared, "pumpIds": ["PU"], "curve": "system"})
    alone = post("/system-curve", {**shared, "pumpId": "PU"})
    rises = {p["flow"]: p for p in station["systemPoints"] if not p["isDuty"]}
    fields = ("head", "converged", "reason", "componentIds")
    compared_points = [
        ({k: rises[p["flow"]][k] for k in fields}, {k: p[k] for k in fields})
        for p in alone["points"]
        if p["flow"] in rises
    ]
    assert len(compared_points) >= 10
    assert all(g == s for g, s in compared_points), compared_points


def test_a_point_s_held_open_states_stop_running_again_once_one_fails_in_an_ended_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A solve with FCVs held open runs again whatever the bound, but not without end (the review
    of F4-F1, F-2: 20 FCVs across a cut beside F4's failing comb took the whole 45 s budget with
    Haswell's OpenBLAS kernel, the limit point 'not converged' turned 'not computed'). Once the
    bound has ended, a point's held-open state after one whose run again failed takes none
    ('aside', ``status.RerunRole``). The floor network with an FCV of 0.015 m³/s on the suction
    line (the limit, equal to the floor) beside F4's failing comb of 10 gates at Cv 1e-9 (W4's
    t_floor15+comb10): the limit point's own solve and its open start run again and fail, ending
    the bound; the state with V1 and VS held open runs again and fails; the state with VS alone
    is left out, where it ran again and failed as F4-F1 was first built. The limit point stays
    'not converged', as on every tree."""
    project = beside_failing_comb(_floor(suction_fcv=0.015))
    reruns = Reruns(monkeypatch)
    with solver_status.rerun_bound() as bound:
        curve = system_curve(project, "PU")
    assert len(reruns.outcomes) == 3, reruns.outcomes
    assert "converged" not in reruns.outcomes
    assert bound.ended is not None
    assert bound.left_out == 1
    [limit] = curve.limit_points
    assert limit.reason is not None
    assert (limit.flow, limit.head, limit.reason.code) == (0.015, None, "not_converged")
    reruns.outcomes.clear()
    api = post("/system-curve", {"project": as_body(project), "pumpId": "PU"})
    assert len(reruns.outcomes) == 3, reruns.outcomes
    assert [compared(p) for p in api["limitPoints"]] == [api_point(limit)]


def test_the_methods_say_a_point_below_the_floor_is_not_solved_again() -> None:
    """The review of F4-F1, RB-4: the System curve item said "a flowing point below the least
    flow that assigned flows need ... is not solved again", where the q = 0 point below a
    positive floor is not solved again either (no retry, no run again: 'outside'). The floor
    line (a floor of 0.01 m³/s and no limit): its q = 0 point is below the floor, and the words
    no longer say "flowing"."""
    project = floor_line(plugged=False)
    state = solve_project(project)
    [item] = [
        i
        for s in state.trace.methods.sections
        for i in s.items
        if i.startswith("System curve of a pump")
    ]
    assert "Read the other way, the cut bounds the flow from below: a point below the least" in item
    assert "a flowing point below" not in item
    [zero, *_] = system_curve(project, "PU").points
    assert zero.reason is not None
    assert (zero.flow, zero.reason.code) == (0.0, "below_floor")
