"""Losses the EGLs cannot resolve, reported from the element's own law (method 1.6.8; CLAUDE.md
D7, D10).

A reported head loss is EGL_from − EGL_to. Behind a nearly closed gate valve the EGLs reach
−1.8e14 m (Cv 1e-5) and −1.8e18 m (Cv 1e-7), where one unit in the last place is 1/32 m and
256 m: to method 1.6.7 a pipe that loses 2.193 m read 2.1875 m, then 0 m, though its flow was
right to 1e-9. The network (proposal solver-limits.md §5 SB-1's shape): R1 (10 m) -> L1 -> gate V1
-> L2 -> tee T1 -> two ways, PB and a chain PA0 -> element -> PA, -> tee T2 -> L3 -> 0.01 m³/s out.

Expected losses are closed forms at the reported flow, from ``fluids`` and the formulas written
out here, never the solver's laws; the threshold is written from the machine epsilon and D7's
1e-7 m.
"""

import math
import re
from typing import Any

import fluids.fittings
import fluids.friction
import pytest
from fluids.constants import g
from scipy.interpolate import PchipInterpolator

from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.solver import solve_project

from .helpers import (
    assigned_flow,
    connection,
    custom_fluid,
    custom_pipe,
    make_project,
    reservoir,
    tee,
)

RHO, MU, EPS = 998.0, 1.0e-3, 4.5e-5
SMALL, LARGE = 0.05, 0.1
CURVE: dict[str, Any] = {
    "id": "C1",
    "name": "C1",
    "points": [
        {"flow": 0.0, "head": 5.0},
        {"flow": 0.002, "head": 4.5},
        {"flow": 0.004, "head": 3.0},
    ],
}
"""The pump's curve (test input)."""
NOTE = "from its own law"


def element(kind: str, cid: str, **fields: Any) -> dict[str, Any]:
    ports = ("suction", "discharge") if kind == "pump" else ("inlet", "outlet")
    return {
        "type": kind,
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "ports": [{"id": p, "nominalSize": LARGE} for p in ports],
        **fields,
    }


def gate(cid: str, cv: float) -> dict[str, Any]:
    return element("valve", cid, valveType="gate", resistance={"kind": "Cv", "value": cv})


ELEMENTS: dict[str, dict[str, Any]] = {
    "valve": gate("E", 20.0),
    "check": element("valve", "E", valveType="check", resistance={"kind": "K", "value": 2.0}),
    "equipment": element(
        "equipment",
        "E",
        rating={"kind": "point", "flow": 0.002, "pressureLoss": 5000.0, "density": RHO},
    ),
    "orifice": element(
        "orifice", "E", boreDiameter=0.03, taps="d_and_d_2", dischargeCoefficient=0.62
    ),
    "pump": element("pump", "E", curveId="C1", status="on", speed=1.0),
}


def solve(
    cv: float, kind: str | None = None, loss_model: str = "ideal", tolerance: float | None = None
) -> SolvedState:
    comps = [
        reservoir("R1", level=10.0),
        gate("V1", cv),
        tee("T1", loss_model=loss_model),
        tee("T2", loss_model=loss_model),
        assigned_flow("AF1", 0.01),
    ]

    def pipe(length: float, d: float = LARGE) -> list[dict[str, Any]]:
        return [custom_pipe(length, d, EPS)]

    conns = [
        connection("L1", ("R1", "port_1"), ("V1", "inlet"), pipes=pipe(10.0)),
        connection("L2", ("V1", "outlet"), ("T1", "run_inlet"), pipes=pipe(10.0)),
        connection("PB", ("T1", "run_outlet"), ("T2", "run_inlet"), pipes=pipe(200.0)),
        connection("L3", ("T2", "run_outlet"), ("AF1", "port_1"), pipes=pipe(10.0)),
    ]
    start = ("T1", "branch")
    if kind is not None:
        item = {**ELEMENTS[kind], "elevation": 3.0}
        a, b = (p["id"] for p in item["ports"])
        comps.append(item)
        conns.append(connection("PA0", start, ("E", a), pipes=pipe(25.0, SMALL)))
        start = ("E", b)
    conns.append(connection("PA", start, ("T2", "branch"), pipes=pipe(100.0, SMALL)))
    project = make_project(
        comps, conns, fluid=custom_fluid(RHO, MU), pump_library=[CURVE] if kind == "pump" else None
    )
    if tolerance is not None:
        project.settings.solver_options.tolerance = tolerance
    state = solve_project(project)
    assert state.converged, state.convergence.message
    return state


def darcy(q: float, length: float, d: float) -> float:
    """h_f = f (L/D) v|v|/(2g), f from fluids' Clamond (Colebrook)."""
    v = q / (math.pi * d * d / 4.0)
    f = float(fluids.friction.Clamond(RHO * abs(v) * d / MU, EPS / d))
    return f * length / d * v * abs(v) / (2.0 * g)


def element_loss(kind: str, q: float) -> float:
    """The element's loss at Q: the law of its rating, K v²/(2g), or ISO 5167-2's relation."""
    v = q / (math.pi * SMALL**2 / 4.0)
    if kind == "equipment":
        return 5000.0 / (RHO * g) * (q / 0.002) ** 2
    if kind == "valve":
        k = float(fluids.fittings.Cv_to_K(20.0, SMALL))
    elif kind == "check":
        k = 2.0
    else:  # ISO 5167-2's pressure loss relation: K = (sqrt(1 − β⁴(1 − C²))/(C β²) − 1)²
        beta, c = 0.03 / SMALL, 0.62
        k = (math.sqrt(1.0 - beta**4 * (1.0 - c * c)) / (c * beta**2) - 1.0) ** 2
    return k * v * v / (2.0 * g)


def notes(state: SolvedState, eid: str) -> list[str]:
    assert state.trace is not None
    return [n for n in state.trace.elements[eid].notes if NOTE in n]


PIPES = {"L2": (10.0, LARGE), "PB": (200.0, LARGE), "PA": (100.0, SMALL), "L3": (10.0, LARGE)}


@pytest.mark.parametrize("cv", [1.0e-4, 1.0e-5, 1.0e-6, 1.0e-7, 1.0e-8])
def test_a_pipe_behind_the_gate_loses_its_own_darcy_loss(cv: float) -> None:
    state = solve(cv)
    for cid, (length, d) in PIPES.items():
        link = state.link_results[cid]
        assert link.head_loss == pytest.approx(darcy(link.flow, length, d), rel=1e-9), cid
        assert link.head_loss == link.friction_head_loss + link.fittings_head_loss
        assert len(notes(state, cid)) == 1, cid
    # the two ways between the tees lose the same (the closed form at the split), as they must
    assert state.link_results["PA"].head_loss == pytest.approx(
        state.link_results["PB"].head_loss, rel=1e-6
    )
    assert state.link_results["PA"].head_loss == pytest.approx(2.19316, abs=1e-4)


@pytest.mark.parametrize("cv", [1.0e-5, 1.0e-7])
def test_where_the_heads_resolve_the_loss_it_stays_their_difference(cv: float) -> None:
    """L1, at heads of 10 m, and the gate itself, whose loss is as large as the heads: its flow
    leaves its law's loss 2e-9 of itself, the heads one unit in the last place."""
    state = solve(cv)
    nodes = state.node_results
    ends = {
        "L1": (state.link_results["L1"].head_loss, "R1:port_1", "V1:inlet"),
        "V1": (state.valve_results["V1"].head_loss, "V1:inlet", "V1:outlet"),
    }
    for eid, (loss, a, b) in ends.items():
        assert loss == nodes[a].egl - nodes[b].egl
        assert not notes(state, eid)


@pytest.mark.parametrize(
    ("kind", "cv"),
    [(k, 1.0e-5) for k in ("valve", "check", "equipment", "orifice")]
    + [("valve", 1.0e-7), ("orifice", 1.0e-7)],
)
def test_every_element_with_a_law_reports_its_own(kind: str, cv: float) -> None:
    state = solve(cv, kind)
    result = {
        "valve": state.valve_results,
        "check": state.valve_results,
        "equipment": state.equipment_results,
        "orifice": state.orifice_results,
    }[kind]["E"]
    assert result.head_loss == pytest.approx(element_loss(kind, result.flow), rel=1e-9)
    # one elevation and one bore on both sides: the static drop is ρ g h
    assert result.pressure_drop == pytest.approx(RHO * g * result.head_loss, rel=1e-9)
    if kind in ("equipment", "orifice"):
        assert result.pressure_loss == RHO * g * result.head_loss
    assert len(notes(state, "E")) == 1
    # the loop between the tees closes, on the reported losses
    way = [state.link_results[c].head_loss for c in ("PA0", "PA")]
    assert math.fsum([*way, result.head_loss]) == pytest.approx(
        state.link_results["PB"].head_loss, rel=1e-6
    )


def test_a_running_pump_reports_its_curves_head() -> None:
    state = solve(1.0e-5, "pump")
    pump = state.pump_results["E"]
    way = [state.link_results[c].head_loss for c in ("PA0", "PA")]
    points = CURVE["points"]
    curve = PchipInterpolator([p["flow"] for p in points], [p["head"] for p in points])
    assert pump.operating_head == pytest.approx(float(curve(pump.operating_flow)), rel=1e-12)
    assert pump.operating_head == pytest.approx(
        math.fsum(way) - state.link_results["PB"].head_loss, rel=1e-6
    )
    assert pump.hydraulic_power == pytest.approx(
        RHO * g * pump.operating_flow * pump.operating_head, rel=1e-12
    )
    assert len(notes(state, "E")) == 1


@pytest.mark.parametrize("cv", [1.0e-5, 1.0e-7])
def test_a_crane_tees_paths_lose_their_k_on_the_combined_velocity_head(cv: float) -> None:
    state = solve(cv, loss_model="crane")
    for tid in ("T1", "T2"):
        branch = state.branch_results[tid]
        head = branch.reference_velocity**2 / (2.0 * g)
        for pid, loss in branch.path_head_losses.items():
            # the K reported is the correlation's at the solved split, within K_TOL of the solve's
            assert loss == pytest.approx(branch.k_factors[pid] * head, abs=1e-6), (tid, pid)
        way = {c: state.link_results[c].head_loss for c in ("PA", "PB")}
    t1, t2 = (state.branch_results[t].path_head_losses for t in ("T1", "T2"))
    assert t1["branch"] + way["PA"] + t2["branch"] == pytest.approx(
        t1["run_outlet"] + way["PB"] + t2["run_inlet"], rel=1e-6
    )


def test_the_trace_shows_the_law_the_difference_and_why() -> None:
    state = solve(1.0e-7)
    assert state.trace is not None
    values = {v.name: v.value for v in state.trace.elements["PA"].intermediates}
    link = state.link_results["PA"]
    nodes = state.node_results
    assert values["Head loss Δh = Σ h_f + Σ h_j"] == link.head_loss
    assert "Head loss Δh = EGL_from − EGL_to" not in values
    solved = nodes["T1:branch"].egl - nodes["T2:branch"].egl
    assert values["EGL_from − EGL_to as solved (not resolved)"] == solved == 0.0
    [note] = notes(state, "PA")
    largest = max(abs(nodes[k].egl) for k in ("T1:branch", "T2:branch"))
    assert f"{largest:.6g} m" in note
    assert f"{4 * 2.0**-52 * largest:.6g} m" in note  # D7's round-off allowance there


@pytest.mark.parametrize("loss_model", ["ideal", "crane"])
def test_the_methods_summary_names_the_elements(loss_model: str) -> None:
    """Those whose loss is their law's, each branch once, and no others; no item where none is."""

    def items(state: SolvedState) -> list[str]:
        assert state.trace is not None
        [section] = [s for s in state.trace.methods.sections if s.title == "Network solution"]
        return [i for i in section.items if "it is the law's" in i]

    [item] = items(solve(1.0e-7, loss_model=loss_model))
    tees = ", 'T1', 'T2'" if loss_model == "crane" else ""
    assert f"Here: 'L2', 'L3', 'PA', 'PB'{tees};" in item
    assert items(solve(1.0, loss_model=loss_model)) == []


def test_the_state_note_quotes_the_difference_its_rule_read() -> None:
    """An open check valve's rule compared the solved EGLs: its inequality quotes them, so the
    printed relation is the one that set the state (CLAUDE.md D10)."""
    state = solve(1.0e-5, "check")
    assert state.trace is not None
    nodes = state.node_results
    solved = nodes["E:inlet"].egl - nodes["E:outlet"].egl
    assert solved != state.valve_results["E"].head_loss
    [note] = [n for n in state.trace.elements["E"].notes if n.startswith("Open:")]
    assert f"EGL_in − EGL_out = {solved:.10g} m" in note


@pytest.mark.parametrize("cv", [1.0, 1.0e-2])
def test_below_the_threshold_every_loss_is_the_difference_bit_for_bit(cv: float) -> None:
    """D7's round-off allowance 4ε|H| passes 1e-7 m only from |H| = 1.13e8 m: below it nothing
    changes. At Cv 1e-2 the far EGLs are −1.8e8 m, above it, and at Cv 1 −1.8e4 m."""
    state = solve(cv, "equipment")
    nodes = state.node_results
    ends = {"PA": ("E:outlet", "T2:branch"), "PB": ("T1:run_outlet", "T2:run_inlet")}
    above = 4 * 2.0**-52 * abs(nodes["T2:branch"].egl) > 1.0e-7
    assert above == (cv == 1.0e-2)
    for cid, (a, b) in ends.items():
        same = state.link_results[cid].head_loss == nodes[a].egl - nodes[b].egl
        assert same != above, cid
        assert bool(notes(state, cid)) == above


@pytest.mark.parametrize("kind", ["valve", "equipment", "orifice"])
def test_the_trace_does_not_call_a_drop_by_law_the_pressures_difference(kind: str) -> None:
    """Behind a gate at Cv 1e-7 both ports read one pressure, and the static drop comes from the
    law's loss: the trace names it so, and gives the pressures' difference beside it (D10)."""
    state = solve(1.0e-7, kind)
    assert state.trace is not None
    values = {v.name: v.value for v in state.trace.elements["E"].intermediates}
    drops = {
        "valve": state.valve_results,
        "equipment": state.equipment_results,
        "orifice": state.orifice_results,
    }[kind]["E"]
    p_in, p_out = (state.node_results[f"E:{p}"].pressure for p in ("inlet", "outlet"))
    by_law = [v for name, v in values.items() if name.startswith("Static pressure drop")]
    assert by_law == [drops.pressure_drop]
    assert drops.pressure_drop > 0.0
    [name] = [n for n in values if n.startswith("Static pressure drop")]
    assert "p_in − p_out" not in name
    assert "from the law's h" in name
    assert values["p_in − p_out as solved (not resolved)"] == p_in - p_out
    assert p_in - p_out != drops.pressure_drop


@pytest.mark.parametrize("tolerance", [None, 1.0e-6, 1.0e-3])
def test_the_change_quoted_is_over_the_solves_own_flow_tolerance(tolerance: float | None) -> None:
    """The flow stop test stops at Tolerance × the largest flow + 1e-14 m³/s (TSD §5.5), and the
    continuity test holds 1e-9 × it: the note's bound is the loss's change over the larger. PB's
    is worked out here from its own Darcy loss."""
    state = solve(1.0e-6, tolerance=tolerance)
    q = state.link_results["PB"].flow
    largest = max(abs(link.flow) for link in state.link_results.values())
    delta = (tolerance or 1.0e-9) * largest + 1.0e-14
    length, d = PIPES["PB"]
    spread = max(abs(darcy(q + s, length, d) - darcy(q, length, d)) for s in (delta, -delta))
    [note] = notes(state, "PB")
    quoted = re.search(r"changes by at most ([0-9.e+-]+) m", note)
    assert quoted is not None
    assert float(quoted[1]) == pytest.approx(spread, rel=0.02)
    assert f"±{delta:.3g} m³/s" in note
