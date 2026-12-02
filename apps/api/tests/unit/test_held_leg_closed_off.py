"""A closed element beyond a Crane tee leg held at zero flow (loose ends C, item 1; CLAUDE.md D9:
closed elements around a closed-off section are re-tested; TSD §5.4 "Branches", "Closed-off
sections" and "Disconnected sections").

A leg whose flow reverses and reverses back is held at zero flow (``status._dead_band``). When
the element beyond it (a pump, PRV, FCV or check valve) closes in the same pass, the nodes
between them have no head. 1.6.4 then kept both: the leg's release test read the missing head as
a dead end, and the closed element's zero-flow re-test took no constraint from the leg, so the
solve converged with the element closed off although the leg's own zero-flow band opens it. A
held port in a disconnected section (assigned flows that do not balance) kept its hold the same
way, and the solve ended "no steady state carries their flows" although one does.

The project JSON in tests/unit/data/held_legs is the only input; no expected number comes from
the solver. Each result is checked with the reference suite's laws (tests/reference, written
without reading services/): every pump's and valve's state is the one its status rule selects at
the reported heads and flows (``network_check.state_problems``, margin −Htol: the rules
exactly), the energy equation of every connection holds, and the elements of the sections
without heads are checked with ``free_levels``. Network A and generator seed 1752 are also solved
with the PRV failed open, a route that never holds the leg: the two must be the same answer
(CLAUDE.md D6, D13).
"""

import json
import math
from pathlib import Path
from typing import Any

import pytest

from opensolve_pipe.models.components import (
    AssignedFlow,
    CheckValve,
    ControlValve,
    IsolationValve,
    Pump,
    ReliefValve,
)
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.solver import solve_project
from tests.reference import element_laws as el
from tests.reference import network_check as nc
from tests.reference.free_levels import free_level_problems

DATA = Path(__file__).parent / "data" / "held_legs"
HEAD_TOL = 1.0e-6
"""m: the energy residual of a connection at the reported flows and heads."""
D6_RELATIVE = 0.005
D6_HEAD = 0.01
"""CLAUDE.md D6: within 0.5 % of the other answer, or 0.01 m of head, whichever is looser."""


def _load(name: str) -> dict[str, Any]:
    record: dict[str, Any] = json.loads((DATA / f"{name}.json").read_text())
    project: dict[str, Any] = record["project"]
    return project


def _solve(project: dict[str, Any]) -> tuple[Project, SolvedState]:
    model = Project.model_validate(project)
    return model, solve_project(model)


def _failed_open(project: dict[str, Any], valve_id: str) -> dict[str, Any]:
    """The project with one control valve held fully open, out of its status rules."""
    edited = json.loads(json.dumps(project))
    [valve] = [c for c in edited["components"] if c["id"] == valve_id]
    valve["status"] = "failed_open"
    return edited


def _states(project: Project, result: SolvedState) -> dict[str, str]:
    """The reported state of every pump and valve with a result (a speed-controlled pump's is
    its control state, CLAUDE.md D11)."""
    states: dict[str, str] = {}
    for c in project.components:
        if isinstance(c, Pump) and c.id in result.pump_results:
            pump = result.pump_results[c.id]
            states[c.id] = pump.control.state if pump.control is not None else pump.status
        elif isinstance(c, ReliefValve) and c.id in result.relief_valve_results:
            states[c.id] = nc.relief_state(
                result.relief_valve_results[c.id].model_dump(by_alias=True)
            )
        elif isinstance(c, IsolationValve | CheckValve | ControlValve) and (
            c.id in result.valve_results
        ):
            states[c.id] = result.valve_results[c.id].state
    return states


def independent_problems(project: Project, result: SolvedState) -> list[str]:
    """What the reference suite's laws find wrong with a converged result (module docstring).

    An element whose two ports have reported heads follows its status rule there. An element
    with no flow and no head across it lies on a dead end (no way out but its own port), where
    a valve's state is a zero-flow label that its rule cannot tell (CLAUDE.md D13); it is left
    out. Elements beside the sections without heads are checked by ``free_level_problems``."""
    flows = {cid: link.flow for cid, link in result.link_results.items()}
    egl = {key: node.egl for key, node in result.node_results.items()}
    states = _states(project, result)
    model = nc.our_model(project)
    problems = [
        f"energy {cid}: {r:.3g} m"
        for cid, r in nc.energy_residuals(project, flows, egl, model).items()
        if abs(r) > HEAD_TOL
    ]
    checked: set[str] = set()
    for c in project.components:
        if c.id not in states or not isinstance(
            c, Pump | IsolationValve | CheckValve | ControlValve | ReliefValve
        ):
            continue
        key_in, key_out = nc.two_port_ends(c)
        if key_in not in egl or key_out not in egl:
            continue
        q = nc.port_inflow(project, key_in, flows)
        if q == 0.0 and abs(egl[key_in] - egl[key_out]) <= 1.0e-9:
            continue  # a dead end: no flow and no head across it
        checked.add(c.id)
    every = {
        c.id: states.get(c.id, "closed")
        for c in project.components
        if isinstance(c, Pump | IsolationValve | CheckValve | ControlValve | ReliefValve)
    }
    problems += [
        p
        for p in nc.state_problems(project, flows, egl, every, -el.HTOL)
        if p.split(":")[0] in checked
    ]
    problems += free_level_problems(project, flows, egl, states, model)
    return problems


def _closed_off(result: SolvedState) -> set[str]:
    """Components a closed-off flag lists (ISOLATED_SECTION)."""
    listed: set[str] = set()
    for flag in result.flags:
        if flag.code == "ISOLATED_SECTION":
            listed.update(str(flag.details.get("componentIds", "")).split(", "))
    return listed


def _same_answer(a: SolvedState, b: SolvedState) -> list[str]:
    """Where two results are not the same answer (CLAUDE.md D6: flows and heads within 0.5 %,
    or 0.01 m of head, whichever is looser)."""
    q_max = max(abs(link.flow) for link in b.link_results.values())
    out = [
        f"flow {cid}: {link.flow} vs {b.link_results[cid].flow}"
        for cid, link in a.link_results.items()
        if abs(link.flow - b.link_results[cid].flow)
        > D6_RELATIVE * max(abs(b.link_results[cid].flow), 1.0e-9 * q_max)
    ]
    out += [
        f"EGL {key}: {node.egl} vs {b.node_results[key].egl}"
        for key, node in a.node_results.items()
        if key in b.node_results
        and abs(node.egl - b.node_results[key].egl)
        > max(D6_RELATIVE * abs(b.node_results[key].egl), D6_HEAD)
    ]
    if set(a.node_results) != set(b.node_results):
        out.append("different nodes have heads")
    return out


@pytest.mark.parametrize(("name", "valve_id"), [("network_a", "PR5"), ("generator_1752", "PR4")])
def test_a_prv_beyond_a_held_leg_opens_as_when_held_open(name: str, valve_id: str) -> None:
    """Network A: a 64 m header feeds a 25 m tank through a PRV set at 29.7 m, beyond T3's
    branch. With the PRV failed open (held open, out of its rules) no leg is held; the active
    PRV must reach the same answer, open, since its rule holds it open there."""
    project = _load(name)
    model, result = _solve(project)
    assert result.converged, result.convergence.message
    assert result.valve_results[valve_id].state == "open"
    assert result.valve_results[valve_id].flow > 0.0
    assert valve_id not in _closed_off(result)
    assert not independent_problems(model, result)
    held_open = solve_project(Project.model_validate(_failed_open(project, valve_id)))
    assert held_open.converged, held_open.convergence.message
    assert not _same_answer(result, held_open)


@pytest.mark.parametrize("name", ["network_b", "network_c"])
def test_a_pump_beyond_a_held_leg_runs(name: str) -> None:
    """Networks B and C: pump PU9 beyond T7's held branch, with less than its shutoff head
    across it at every head in the leg's zero-flow band (1.6.4 reported it at no flow, closed
    off). Its rule opens it, and it runs forward."""
    model, result = _solve(_load(name))
    assert result.converged, result.convergence.message
    pump = result.pump_results["PU9"]
    assert pump.status == "running"
    assert pump.operating_flow > 0.0
    assert "PU9" not in _closed_off(result)
    assert not independent_problems(model, result)


@pytest.mark.parametrize("name", ["generator_7868", "small_5824"])
def test_a_held_leg_beside_a_disconnected_section_is_released(name: str) -> None:
    """Generator seed 7868 and small network 5824: the held leg's port lies in a section whose
    assigned flows do not balance and that no fixed head reaches, so its level runs away
    (below the leg's band with a net demand, above with a net supply) and the leg is released
    toward it (TSD §5.4 "Disconnected sections"). 1.6.4 kept the hold and ended "no steady state
    carries their flows"; a steady state exists, and every rule holds in it."""
    model, result = _solve(_load(name))
    assert result.converged, result.convergence.message
    assert not independent_problems(model, result)
    supplies = {c.id: c.flow for c in model.components if isinstance(c, AssignedFlow)}
    for cid, flow in supplies.items():  # every assigned flow is carried (continuity)
        [conn] = [c for c in model.connections if cid in (c.from_component_id, c.to_component_id)]
        sign = 1.0 if conn.to_component_id == cid else -1.0
        assert math.isclose(sign * result.link_results[conn.id].flow, flow, rel_tol=1.0e-9)
