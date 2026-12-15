"""The per-request bound on the run again with bridge steps (proposal solver-limits.md §5 SB-1 and
§10 'Slice C', the slice's review F4, decided at the merge of slices A and C; method 1.6.7;
CLAUDE.md D10, D14).

A solve that ends not converged on a singular Newton step on which a bridge step is available
runs again taking bridge steps (``status.run_outer_loop``, step 4). A request that solves many
times (a system curve's points, a pump group's curves, a goal seek's trials, /solve's own system
curves) ran again at every such solve: on a comb of 100 nearly closed gates behind one, where
every run again fails, /system-curve took 0.38 s on 1.6.6 and the whole 45 s budget on 1.6.7 as
slice C first built it, 25 or 26 of its 41 points not computed. Within one API request
(``workers.run_solve`` enters ``status.rerun_bound``), once a run again has ended without a
converged answer that stands, the request's later solves take none and their first run's answer
stands; a run again that converges stops none. Outside a request (a bare ``solve_project`` or
``system_curve``, scripts, the corpus comparison) every such solve runs again, as before.

The networks are the review's (rev-C2/review-adversarial/exp4_syscurve.py, 'ideal af'): R1 (10 m)
-> the pump PU -> an ideal tee TA, its run to R2 (15 m), its branch through the gate V0 into a comb
of k ideal tees, each tee's branch a gate before a plug, the comb's run ending at AF (0.01 m³/s
out). With k = 0 every run again converges (V0 before an assigned flow, slice C's closed form);
with k = 10 or 100 at Cv 1e-9 every run again fails ('first_stands', bridges within bridges, with
either OpenBLAS kernel, measured), and every point and trial ends not converged as on 1.6.6.
"""

import itertools
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.api import SolveOptions
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.budget import SolveDeadlineError
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.gga import BridgeSteps
from opensolve_pipe.services.solver.system_curve import system_curve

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
from .test_singular_step import SINGULAR, bridge, valve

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


def comb_dict(k: int, cv: float) -> dict[str, Any]:
    """The review's comb (module docstring) as the API takes it, at Maximum iterations 1000."""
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
    comps.append(assigned_flow("PE", 0.01))
    conns.append(connection("ME", prev, ("PE", "port_1"), pipes=_pipes()))
    return project_dict(
        comps,
        conns,
        fluid=custom_fluid(998.0, 1.0e-3),
        max_iterations=1000,
        pump_library=[CURVE],
    )


def comb(k: int, cv: float) -> Project:
    return Project.model_validate(comb_dict(k, cv))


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


LEFT_OUT = (
    r"the run again with bridge steps \(method 1\.6\.7\) was left out of (\d+) of {}' solves, "
    r"each keeping its first run's answer: an earlier solve of the request ran again without a "
    r"converged answer that stands, after which no solve of the request runs again "
    r"\(status\.rerun_bound\)"
)
"""The words of the pump trace's 'System curve:' note, the group's methods item and the goal
seek's (CLAUDE.md D10), ``{}`` the solves' owners. "Without a converged answer that stands", not
"did not converge": a run again that converges and does not stand ('overflow', 'unresolved') ends
the bound too (``test_a_bound_ended_by_a_converged_run_again_that_does_not_stand_says_so``)."""


# --------------------------------------------------------------------------- the review's comb


def test_the_combs_system_curve_runs_again_once_and_answers_every_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slice's review, F4: the comb of 100 nearly closed gates behind one (306 components, Cv
    1e-9, Maximum iterations 1000), its pump's /system-curve of 41 points. As slice C first built
    it, every point's solve ran again (about 2.8 s each with SkylakeX's OpenBLAS kernel, failing
    every time), and the request ran out of its 45 s budget with 25 or 26 points not computed
    (0.38 s on 1.6.6). Now only the first failing point runs again; the others keep their first
    run's answer, and every point comes back with its reason, as on 1.6.6, well within the
    budget."""
    reruns = Reruns(monkeypatch)
    body = {"project": comb_dict(100, 1.0e-9), "pumpId": "PU", "numPoints": 41}
    curve = post("/system-curve", body)
    points = curve["points"]
    assert len(points) == 41
    assert reruns.outcomes == ["first_stands"]
    assert [p["reason"] for p in points] == ["not_converged"] * 41
    assert all(p["head"] is None for p in points)
    assert all(p["message"].startswith(f"not converged: {SINGULAR}") for p in points)


def test_a_bare_system_curve_runs_again_at_every_failing_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside a request no bound is set (``status.rerun_bound``): a bare ``system_curve`` runs
    again at every point whose solve fails, as slice C built it (a guard: no answer of a call
    outside the API, the corpus comparison's among them, changes)."""
    assert solver_status.current_rerun_bound() is None
    reruns = Reruns(monkeypatch)
    curve = system_curve(comb(10, 1.0e-9), "PU", num_points=3)
    assert [p.reason.code if p.reason else None for p in curve.points] == ["not_converged"] * 3
    assert reruns.outcomes == ["first_stands"] * 3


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


def test_a_goal_seeks_trials_stop_running_again_once_one_does_not_converge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every trial of a goal seek is a solve of the request: on the comb of 10 gates every trial
    fails, so only the first runs again; the others keep their first run's answer, and the goal
    seek's methods section says how many of its evaluations' solves took no run again, and why
    (CLAUDE.md D10)."""
    reruns = Reruns(monkeypatch)
    body = {
        "project": comb_dict(10, 1.0e-9),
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
    result = post("/goal-seek", body)["result"]
    evaluations = result["evaluations"]
    assert len(evaluations) > 1
    assert [e["outcome"] for e in evaluations] == ["not_converged"] * len(evaluations)
    assert reruns.outcomes == ["first_stands"]
    [item] = [i for i in result["methods"]["items"] if "run again with bridge steps" in i]
    found = re.fullmatch(LEFT_OUT.format("the evaluations") + r"\.", item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) == len(evaluations) - 1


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


def test_a_scenario_cases_system_curve_runs_again_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A scenario case's system curve is one request too: on the comb of 10 gates with R2 lowered
    by a scenario, only its first failing point runs again; its /solve, one solve, runs again as
    a bare solve does."""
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
    assert reruns.outcomes == ["first_stands"]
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
    many of its points' solves took none, and why."""
    project = comb(0, 1.0e-6)
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 2)  # the solve's own run again is the first
    body = {"project": as_body(project), "options": {"systemCurvePoints": 5}}
    state = post("/solve", body)["solvedState"]
    assert state["converged"]
    assert reruns.outcomes == ["converged", "out_of_time"]
    assert state["pumpResults"]["PU"]["systemCurve"] == []
    [note] = [n for n in state["trace"]["elements"]["PU"]["notes"] if n.startswith("System curve:")]
    found = re.search("; " + LEFT_OUT.format("its points") + r"\.$", note)
    assert found is not None, note
    assert int(found.group(1)) == 9  # the first point's second start, both of each other's
    assert "0 of 5 flows" in note


def test_a_bare_solves_curves_say_nothing_of_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside a request the curves' points run again at every failing solve, and the note says
    nothing of the bound."""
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
    case converges on its run again, and with the first point's run again cut short the group's
    methods section says how many of the curve's points' solves took none, and why."""
    reruns = Reruns(monkeypatch)
    deadline_at(monkeypatch, 2)  # the case's own run again is the first
    body = {
        "project": comb_dict(0, 1.0e-6),
        "pumpIds": ["PU"],
        "curve": "system",
        "flowMax": 0.03,
        "numPoints": 5,
    }
    curve = post("/pump-group-curve", body)
    assert curve["converged"]
    assert reruns.outcomes[:2] == ["converged", "out_of_time"]
    assert len(reruns.outcomes) == 2
    [item] = [i for i in curve["methods"]["items"] if "run again with bridge steps" in i]
    found = re.fullmatch(LEFT_OUT.format("the curve's points") + r"\.", item[0].lower() + item[1:])
    assert found is not None, item
    assert int(found.group(1)) > 0


def test_a_solve_left_out_says_so_in_its_methods_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inside a bound whose run again has failed, a solve that would run again keeps its first
    run's answer, message and counts (``run_outer_loop`` with bridge steps not taken), and its
    methods item says why it was not run again (CLAUDE.md D10). A converged run again leaves the
    bound open."""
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
        assert bound.ended == "first_stands"
        left = solve_project(project)
        assert bound.left_out == 1
    assert reruns.outcomes == ["converged", "first_stands"]
    assert left.convergence.message == ran.convergence.message == first.message
    assert (left.convergence.inner_iterations, left.convergence.outer_iterations) == (
        first.inner_iterations,
        first.outer_iterations,
    )
    assert ran.convergence.inner_iterations > first.inner_iterations
    items = [i for s in left.trace.methods.sections for i in s.items if "bridge step" in i]
    assert items[-1].endswith(
        "Its first run did not converge and met a singular Newton step on which a bridge step was "
        "available; it was not run again taking bridge steps: an earlier solve of this request "
        "ran again without a converged answer that stands, after which no solve of the request "
        "runs again (status.rerun_bound), and the first run's answer stands as it was."
    ), items


def test_a_bound_ended_by_a_converged_run_again_that_does_not_stand_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge's integrator: a run again that converges but does not stand ends the bound as a
    failed one does (``RerunBound``: any outcome but 'converged'). The slice's review's F3 network
    (``test_bridge_steps.huge_valve``: V1 at c = 1e306 s²/m⁵ before 1 m³/s out) runs again to a
    converged answer whose pressures overflow ('overflow'), the first run's answer standing; a
    later solve of the same bound takes no run again, and its methods item says that the earlier
    solve ran again without a converged answer that stands, not that it did not converge, which
    is false here (CLAUDE.md D10). The trace note's and the groups' and the goal seek's words
    (``status.rerun_bound_words``) say the same."""
    from .test_bridge_steps import huge_valve

    project = huge_valve(1.0e306, 1.0)
    reruns = Reruns(monkeypatch)
    with solver_status.rerun_bound() as bound:
        ran = solve_project(project)
        assert bound.ended == "overflow"  # converged, its pressures not finite numbers
        left = solve_project(project)
        assert bound.left_out == 1
    assert reruns.outcomes == ["overflow"]
    assert not ran.converged
    assert left.convergence.message == ran.convergence.message
    item = [i for s in left.trace.methods.sections for i in s.items if "bridge step" in i][-1]
    assert (
        "it was not run again taking bridge steps: an earlier solve of this request ran again "
        "without a converged answer that stands, after which no solve of the request runs again "
        "(status.rerun_bound)"
    ) in item, item
    assert "ran again and did not converge" not in item
    words = solver_status.rerun_bound_words(1, "its points")
    assert re.fullmatch(LEFT_OUT.format("its points"), words) is not None, words
    assert "did not converge" not in words


def test_a_bound_entered_inside_another_is_the_outer_one() -> None:
    """A request's work entered again inside it (``rerun_bound`` nested) shares the request's
    bound, so one request is bounded once; outside any, none is set."""
    with solver_status.rerun_bound() as outer, solver_status.rerun_bound() as inner:
        assert inner is outer
        assert solver_status.current_rerun_bound() is outer
    assert solver_status.current_rerun_bound() is None
