"""The first crossing of a pump's own head balance (proposal solver-limits.md §4, method 1.6.7;
CLAUDE.md D9: a pump started from rest reaches the lowest stable root;
``status._first_running_point``).

A fixed-speed pump on a curve that rises at zero flow can meet the system at several running
points. Newton's step from zero flow, or from a reverse root of the start tangent, does not choose
among them: the GGA Jacobian floors such a pump's slope, so its first step is long and its sign is
the round-off residual's, decided by the linear solve's last bits, which differ between OpenBLAS
kernels. Since 1.6.7 a single retried pump (``_no_fixed_point``), or a single open one converged
at zero flow, has its open state started from the first crossing of its own head balance
m(Q) = s² H₀(Q/s) − (EGL_d − EGL_s) at the scanned flows (the curve's points and four equal parts
of each rising piece), the right side from solves with its flow fixed, as for its system curve.

Every expected flow comes from the line's own head balance written out here: SciPy's PCHIP through
the curve's points against Darcy–Weisbach with fluids' Colebrook (``test_pump_above_shutoff``'s
helpers, the line of ``derivations_messages_a2.PumpLine``), roots by brentq; none from solver code
(CLAUDE.md D8). Curves and networks are test inputs.
"""

import json
import math
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from itertools import count, pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.builder import BuiltNetwork, build_network
from tests.reference.case_format import (
    connect,
    control_valve,
    crane_tee,
    custom_fluid,
    custom_pipe,
    ideal_tee,
    make_project,
    pump_curve,
    reservoir,
)
from tests.reference.case_format import pump as pump_component
from tests.reference.derivations_messages_a2 import DROOPING, FLUID_NAME, H_R1, MU, RHO, PumpLine
from tests.reference.line import Line
from tests.unit.test_pump_above_shutoff import SHAPES, D, avx2, mismatch, pump_head, running_points

TWO_MAXIMA = SHAPES["two_maxima"]
HIGH_SECOND = ((0.0, 30.0), (0.01, 31.0), (0.02, 29.0), (0.03, 36.0), (0.04, 20.0))
LATE_PEAK = ((0.0, 30.0), (0.01, 30.5), (0.02, 29.0), (0.03, 29.5), (0.04, 34.0))
HUMP = ((0.0, 30.0), (0.01, 32.0), (0.02, 29.0), (0.03, 32.0), (0.04, 20.0))
SCAN_MISS = ((0.0, 30.0), (0.01, 30.540683), (0.02, 30.240683), (0.03, 32.740683), (0.04, 20.0))
"""A curve with a local minimum just above the tie's system curve (the design review's
scan_miss.py): its first stable crossing and the next, unstable, one lie within one scanned part."""
TINY_RISE = ((0.0, 30.0), (0.01, 30.05), (0.02, 25.0), (0.03, 15.0))
SLOW_RISE = ((0.0, 30.0), (0.01, 30.2), (0.02, 30.4), (0.03, 30.6), (0.04, 20.0))
RL_48 = ((0.0, 30.0), (0.01, 31.87), (0.02, 24.78), (0.03, 33.83), (0.04, 11.36))
"""The 1.6.6 review's random line rl_48 (families.rand_lines, seed 166), at speed 0.8 on 10 m +
20 m pipes at the tie: on 1.6.7's first two triggers it converged closed at no flow with either
kernels, the head across it 19.20000000000001 m against its 19.2 m shutoff head."""
PARTS = 4
"""Equal parts of each rising piece of the curve that the search scans (proposal §4)."""
TIE = H_R1 + 30.0
"""m: R2 with the static head equal to the 30 m shutoff head (round inputs)."""
ROUGHNESS = 4.5e-5
"""m: the pipes' roughness (``PumpLine``'s)."""

_clients = count(1)


def first_stable_roots(
    points: Sequence[tuple[float, float]], h2: float, lengths: tuple[float, float]
) -> list[float]:
    """The stable running points of a line, in order: roots of the head balance where pump head
    less system head turns from + to − (the pump's head rises slower than the system's)."""
    f = mismatch(points, h2, lengths)
    return [q for q in running_points(points, h2, lengths) if f(q - 1.0e-7) > 0.0 > f(q + 1.0e-7)]


def scanned_flows(points: Sequence[tuple[float, float]], s: float = 1.0) -> list[float]:
    """The flows the search scans (proposal §4): the curve's points at speed s (after Q = 0), and
    PARTS − 1 more inside each piece between points where the curve rises."""
    xs = [q * s for q, _ in points]
    flows, heads = zip(*points, strict=True)
    curve = PchipInterpolator(flows, heads)
    grid: list[float] = []
    for x0, x1 in pairwise(xs):
        parts = PARTS if float(curve(x1 / s)) > float(curve(x0 / s)) else 1
        grid += [x0 + (x1 - x0) * j / parts for j in range(1, parts + 1)]
    return grid


def ladder(base: Project, rungs: int) -> Project:
    """``base`` plus a separate ladder of 2 × ``rungs`` Crane tees between four reservoirs of its
    own (the design review's big.py): no flow passes between it and the pump's line, so the line's
    running points are unchanged, while every solve of the network is a larger network's."""
    d = 0.1
    components = list(base.components)
    connections = list(base.connections)

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [custom_pipe(d, length, ROUGHNESS)])

    components += [
        reservoir("R3", 0.0, 10.0, nominal_size=d),
        reservoir("R4", 0.0, 0.0, nominal_size=d),
        reservoir("R5", 0.0, 8.0, nominal_size=d),
        reservoir("R6", 0.0, 1.0, nominal_size=d),
    ]
    for i in range(rungs):
        components += [crane_tee(f"A{i}", 0.0, nominal_size=d), crane_tee(f"B{i}", 0.0, d)]
        connections.append(pipe(f"G{i}", f"A{i}:branch", f"B{i}:branch", 5.0 + (i % 7)))
    connections.append(pipe("TA0", "R3:port_1", "A0:run_inlet", 10.0))
    connections.append(pipe("TB0", "R5:port_1", "B0:run_inlet", 10.0))
    for i in range(rungs - 1):
        connections.append(
            pipe(f"TA{i + 1}", f"A{i}:run_outlet", f"A{i + 1}:run_inlet", 3.0 + (i % 5))
        )
        connections.append(
            pipe(f"TB{i + 1}", f"B{i}:run_outlet", f"B{i + 1}:run_inlet", 4.0 + (i % 3))
        )
    connections.append(pipe("TAE", f"A{rungs - 1}:run_outlet", "R4:port_1", 10.0))
    connections.append(pipe("TBE", f"B{rungs - 1}:run_outlet", "R6:port_1", 10.0))
    return base.model_copy(update={"components": components, "connections": connections})


def network(
    points: Sequence[Sequence[float]],
    h2: float,
    l1: float,
    l2: float,
    rungs: int = 0,
    speed: float = 1.0,
) -> Project:
    """The pump line R1 (2 m) → L1 → PU → L2 → R2 (``PumpLine``), PU at ``speed``, with a Crane
    ladder beside it."""
    curve = tuple((float(q), float(h)) for q, h in points)
    line = PumpLine(curve, h2, speed=speed, l1=l1, l2=l2).project()
    return ladder(line, rungs) if rungs else line


def parallel(
    curve_a: Sequence[tuple[float, float]],
    curve_b: Sequence[tuple[float, float]],
    h2: float,
    speed: float = 1.0,
    lengths: tuple[float, ...] = (10, 10, 10, 10, 10, 20),
) -> Project:
    """Two pumps in parallel between ideal tees (the 1.6.6 review's families.parallel)."""

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [custom_pipe(D, length, ROUGHNESS)])

    components = [
        reservoir("R1", 0.0, H_R1, nominal_size=D),
        ideal_tee("T1", 0.0, nominal_size=D),
        pump_component("PA", 0.0, "CA", speed=speed, nominal_size=D),
        pump_component("PB", 0.0, "CB", speed=speed, nominal_size=D),
        ideal_tee("T2", 0.0, nominal_size=D),
        reservoir("R2", 0.0, h2, nominal_size=D),
    ]
    l1, l2, l3, l4, l5, l6 = lengths
    connections = [
        pipe("L1", "R1:port_1", "T1:run_inlet", l1),
        pipe("L2", "T1:run_outlet", "PA:suction", l2),
        pipe("L3", "T1:branch", "PB:suction", l3),
        pipe("L4", "PA:discharge", "T2:run_inlet", l4),
        pipe("L5", "PB:discharge", "T2:branch", l5),
        pipe("L6", "T2:run_outlet", "R2:port_1", l6),
    ]
    return make_project(
        "parallel",
        "Two pumps in parallel (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[pump_curve("CA", curve_a), pump_curve("CB", curve_b)],
    )


def built_of(project: Project) -> BuiltNetwork:
    return build_network(project, fluid_properties(project.fluid))


def outer_loop(project: Project, **kwargs: Any) -> solver_status.OuterLoopResult:
    options = project.settings.solver_options
    return solver_status.run_outer_loop(
        built_of(project),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        **kwargs,
    )


def same_answer(a: solver_status.OuterLoopResult, b: solver_status.OuterLoopResult) -> None:
    """Bit for bit: flows, heads, statuses, counts and message."""
    assert np.array_equal(a.gga.flows, b.gga.flows)
    assert np.array_equal(a.gga.heads, b.gga.heads)
    assert {c: k.status for c, k in a.controls.items()} == {
        c: k.status for c, k in b.controls.items()
    }
    assert (a.converged, a.message) == (b.converged, b.message)
    assert (a.inner_iterations, a.outer_iterations) == (b.inner_iterations, b.outer_iterations)


def pump_flow(outcome: solver_status.OuterLoopResult, pump_id: str = "PU") -> float:
    return float(outcome.gga.flows[outcome.controls[pump_id].link])


# --------------------------------------------------------------------------- the answers

PROBE = """
import ctypes, glob, json, os, sys
import scipy
from opensolve_pipe.services.solver import solve_project
from tests.unit.test_first_running_point import network
def core():
    where = os.path.join(os.path.dirname(scipy.__file__), os.pardir, "scipy.libs")
    for lib in glob.glob(os.path.join(where, "*openblas*")):
        name = getattr(ctypes.CDLL(lib), "scipy_openblas_get_corename", None)
        if name is not None:
            name.restype = ctypes.c_char_p
            return name().decode()
    return None
state = solve_project(network(**json.loads(sys.argv[1])))
pump = state.pump_results.get("PU")
print(json.dumps([core(), state.converged, state.convergence.message,
                  None if pump is None else pump.status,
                  None if pump is None else pump.operating_flow]))
"""
"""Solves ``network`` in a process of its own, so that OPENBLAS_CORETYPE chooses its kernels, and
reports the core SciPy's OpenBLAS ran (``test_pump_above_shutoff.KERNEL_PROBE``), the solve's
convergence and PU's status and flow: a solve with no result for PU reports None for them."""


def on_every_kernel(spec: dict[str, Any], expected: float) -> dict[str | None, float]:
    """Solves ``spec`` with the default kernels and, where the processor has AVX2, OpenBLAS's
    Haswell kernels, and checks PU runs at ``expected`` with each; returns PU's flow by kernels
    (None: the default ones)."""
    ran: dict[str | None, str | None] = {}
    flows: dict[str | None, float] = {}
    for kernels in (None, "Haswell") if avx2() else (None,):
        env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_CORETYPE"}
        if kernels is not None:
            env["OPENBLAS_CORETYPE"] = kernels
        api = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (env.get("PYTHONPATH"), api) if p)
        done = subprocess.run(
            [sys.executable, "-c", PROBE, json.dumps(spec)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        core, converged, message, status, flow = json.loads(done.stdout.strip().splitlines()[-1])
        ran[kernels] = core
        assert (converged, status) == (True, "running"), (kernels, core, message, flow)
        assert flow == pytest.approx(expected, rel=1e-9), (kernels, core, flow, expected)
        flows[kernels] = flow
    if ran.get("Haswell") != "Haswell":  # no AVX2 here, or no OpenBLAS that says which core ran
        pytest.skip(f"OpenBLAS's Haswell kernels did not run here (cores run: {ran})")
    return flows


TIES = {
    "two_maxima_2_2": (TWO_MAXIMA, (2.0, 2.0), 0.01456179),
    "high_second_10_20": (HIGH_SECOND, (10.0, 20.0), 0.01235223),
    "late_peak_10_20": (LATE_PEAK, (10.0, 20.0), 0.01016493),
}
"""Lines at the tie (proposal §4's tests; their first stable roots as the proposal quotes them)."""


@pytest.mark.parametrize("case", sorted(TIES))
def test_a_tie_reaches_the_first_running_point_whatever_the_math_kernels(case: str) -> None:
    """At the tie, zero flow balances the pump too, and on 1.6.6 the linear solve's last bits
    decided where it went: Haswell's kernels ran two_maxima at its later stable root 0.03168 and
    the default ones ended 'statuses oscillate'; high_second ran at 0.03266 on Haswell; late_peak
    at 0.0 on Haswell. Since 1.6.7 each reaches its first stable root with either kernels."""
    points, lengths, quoted = TIES[case]
    stable = first_stable_roots(points, TIE, lengths)
    assert stable[0] == pytest.approx(quoted, rel=1e-6)
    spec = {"points": points, "h2": TIE, "l1": lengths[0], "l2": lengths[1]}
    on_every_kernel(spec, stable[0])


def test_a_tie_line_beside_a_crane_ladder_reaches_the_first_running_point() -> None:
    """The two-maxima tie line on 2 m + 2 m pipes beside a separate ladder of two Crane tees (the
    design review's big.py, n = 1): on 1.6.6 Haswell's kernels converged with PU open at 0.0 m³/s
    and no retry, and the default ones did not converge. An open pump converged at zero flow on a
    curve that rises there is searched too (the review's trigger), so both reach the first stable
    root, 0.01456179 m³/s; the design's prototype, which searched only at a retry, left Haswell's
    at zero flow."""
    stable = first_stable_roots(TWO_MAXIMA, TIE, (2.0, 2.0))
    assert stable[0] == pytest.approx(0.01456179, rel=1e-6)
    spec = {"points": TWO_MAXIMA, "h2": TIE, "l1": 2.0, "l2": 2.0, "rungs": 1}
    on_every_kernel(spec, stable[0])


CLOSED_TIES = {
    "rl_110": ((30.0, 32.43, 29.99, 30.71, 13.88), 0.0145395),
    "rl_256": ((30.0, 31.76, 26.18, 28.11, 24.34), 0.0108730),
    "rl_415": ((30.0, 32.47, 29.63, 32.62, 17.4), 0.0137365),
}
"""The closed ties of the 1.6.6 review's random lines (families.rand_lines, seed 166): heads at 0,
0.01, 0.02, 0.03 and 0.04 m³/s, the pump at speed 0.8 on 2 m + 2 m pipes, R2 at the tie
(H_R1 + 0.8² × 30 m: the static head equals the shutoff head s² H₀(0) = 19.2 m), and their first
stable roots as the design quotes them (A-2). On 1.6.7's first two triggers each was closed at no
flow with one of the kernels (rl_110 and rl_256 with the default ones, rl_415 with Haswell's), with
the head across it 19.200000000000017 m against the 19.2 m shutoff head, and ran at its first root
with the other (A-2's three line splits)."""
CLOSED_TIE_SPEED = 0.8


def scaled(points: Sequence[tuple[float, float]], s: float) -> tuple[tuple[float, float], ...]:
    """The curve's points at speed s by the affinity laws, (s Q, s² H): PCHIP through them is
    s² H₀(Q/s) (its slopes scale alike)."""
    return tuple((s * q, s * s * h) for q, h in points)


@pytest.mark.parametrize("case", sorted(CLOSED_TIES))
def test_a_closed_tie_reaches_the_first_running_point_whatever_the_math_kernels(case: str) -> None:
    """A pump closed at the tie, the head across it within round-off of its shutoff head: whether
    its rule re-opens it (EGL_d − EGL_s ≤ s² H₀(0)) is decided by the linear solve's last bits, so
    it is re-opened from the first crossing of its own head balance (the closed tie's trigger,
    proposal solver-limits.md §4 T3). Each reaches its first stable root with either kernels, the
    flows bit for bit the same."""
    heads, quoted = CLOSED_TIES[case]
    points = tuple(zip((0.0, 0.01, 0.02, 0.03, 0.04), heads, strict=True))
    s = CLOSED_TIE_SPEED
    h2 = H_R1 + s * s * 30.0
    stable = first_stable_roots(scaled(points, s), h2, (2.0, 2.0))
    assert stable[0] == pytest.approx(quoted, rel=1e-5)
    spec = {"points": points, "h2": h2, "l1": 2.0, "l2": 2.0, "speed": s}
    flows = on_every_kernel(spec, stable[0])
    assert len(set(flows.values())) == 1, flows  # bit for bit


def test_a_pump_closed_a_micrometre_above_its_shutoff_head_stays_at_no_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS-2 (the owner's choice, CLAUDE.md D9): a pump whose head across it closed is above its
    shutoff head is held at no flow. The closed tie's band is round-off, max(8 ulp of the shutoff
    head, 1e-9 m), so a genuine offset is no tie: the two-maxima line on 2 m + 2 m pipes with R2
    1e-6 m above the tie is not searched and stays at no flow, its head across it the static head.
    (With the band at HTOL, 1e-4 m, the 1.6.6 review's extension searched such pumps.)"""
    watch = Searches(monkeypatch)
    state = solve_project(network(TWO_MAXIMA, TIE + 1.0e-6, 2.0, 2.0))
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert (pump.status, pump.operating_flow) == ("no_flow", 0.0)
    assert pump.operating_head == pytest.approx(TIE + 1.0e-6 - H_R1, abs=1e-12)
    assert not watch.calls
    assert not any("first crossing" in n for n in state.trace.elements["PU"].notes)


def test_the_closed_tie_band_is_round_off() -> None:
    """The closed tie's band, max(8 ulp of the shutoff head, 1e-9 m) (status.closed_tie_band, as
    measured): 1e-9 m at the families' shutoff heads (8 ulp of 30 m is 2.8e-14 m), 8 ulp where the
    shutoff head is so large that 8 of its ulps exceed 1e-9 m. Inside it: the measured ties, up to
    28 ulp of a 30 m shutoff head (a series pump), and 19.200000000000017 m against 19.2 m (the
    random lines). Outside: the smallest genuine offset in the families, 1e-6 m, and a gain its
    rule did not see (NaN beside a closed-off section) or could not hold (infinite)."""
    band = solver_status.closed_tie_band
    assert band(30.0) == 1.0e-9
    assert band(19.2) == 1.0e-9
    assert 8.0 * math.ulp(30.0) < 1.0e-9
    big = 2.0**30
    assert band(big) == 8.0 * math.ulp(big) > 1.0e-9
    tie = solver_status.at_closed_tie
    assert tie(19.200000000000017, 19.2)
    assert tie(30.0 + 28.0 * math.ulp(30.0), 30.0)
    assert tie(30.0 + 9.0e-10, 30.0)
    assert tie(big + 8.0 * math.ulp(big), big)
    assert not tie(big + 9.0 * math.ulp(big), big)
    assert not tie(30.000000999999997, 30.0)
    assert not tie(30.0 + 1.0e-6, 30.0)
    assert not tie(math.nan, 30.0)
    assert not tie(math.inf, 30.0)


def test_a_retried_pump_off_the_tie_reaches_the_first_running_point() -> None:
    """D9 *Which root*'s line: the hump curve on 2 m + 2 m pipes, R2 31.95 m (0.05 m below the
    tie): stable roots 0.015888 and 0.033061 m³/s. Its retry is searched; 1.6.6 reported the
    second root with every kernel."""
    stable = first_stable_roots(HUMP, 31.95, (2.0, 2.0))
    assert len(stable) == 2
    assert stable[0] == pytest.approx(0.0158877, rel=1e-5)
    state = solve_project(network(HUMP, 31.95, 2.0, 2.0))
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert pump.status == "running"
    assert pump.operating_flow == pytest.approx(stable[0], rel=1e-9)
    assert pump.operating_head == pytest.approx(pump_head(HUMP, stable[0]), rel=1e-9)


def test_the_running_point_is_the_first_crossing_of_its_own_system_curve() -> None:
    """The flow /solve reports lies between the two points of POST /api/v1/system-curve (201
    points) where the pump head (PCHIP through the curve's points) less the system head first
    turns from + to −: the curve the user sees. On 1.6.6, 0.03306 m³/s lay beyond it."""
    from fastapi.testclient import TestClient

    from opensolve_pipe.main import app

    project = network(HUMP, 31.95, 2.0, 2.0)
    body = project.model_dump(mode="json", by_alias=True, exclude_none=True)
    client = TestClient(app, client=(f"198.51.121.{next(_clients)}", 50000))
    response = client.post(
        "/api/v1/solve", json={"project": body, "options": {"includeSystemCurve": False}}
    )
    assert response.status_code == 200, response.text[:500]
    flow = response.json()["solvedState"]["pumpResults"]["PU"]["operatingFlow"]
    response = client.post(
        "/api/v1/system-curve", json={"project": body, "pumpId": "PU", "numPoints": 201}
    )
    assert response.status_code == 200, response.text[:500]
    points = [(p["flow"], p["head"]) for p in response.json()["points"]]
    assert len(points) == 201
    assert all(head is not None for _, head in points)
    balance = [(q, pump_head(HUMP, q) - head) for q, head in points if q > 0.0]
    crossing = next((a, b) for (a, fa), (b, fb) in pairwise(balance) if fa > 0.0 >= fb)
    assert crossing[0] <= flow <= crossing[1], (flow, crossing)


# --------------------------------------------------------------------------- the scan's limit


def test_the_search_finds_the_first_crossing_at_the_scanned_flows_not_every_root() -> None:
    """The search's claim is the first crossing at the scanned flows, the curve's points and four
    equal parts of each rising piece, not the first root (proposal §4, *Words, and their limit*).
    On the scan-miss line at the tie (2 m + 2 m), the curve's local minimum lies just above the
    system curve: its first stable root, 0.020024 m³/s, and the next, unstable, one, 0.020292 m³/s,
    both lie inside one scanned part, (0.02, 0.0225) m³/s, where m > 0 at both ends; the search
    returns the next crossing, near 0.0336 m³/s. A certified scan is in Later (§7). The line is
    solved directly, as for a retry: in a solve this pump is held, not searched."""
    lengths = (2.0, 2.0)
    f = mismatch(SCAN_MISS, TIE, lengths)
    stable = first_stable_roots(SCAN_MISS, TIE, lengths)
    roots = running_points(SCAN_MISS, TIE, lengths)
    assert stable[0] == pytest.approx(0.020024, abs=1e-6)  # the premise: a pair inside one part
    assert roots[1] == pytest.approx(0.020292, abs=1e-6)
    assert 0.02 < roots[0] < roots[1] < 0.0225
    assert f(0.02) > 0.0
    assert f(0.0225) > 0.0

    project = network(SCAN_MISS, TIE, *lengths)
    built = built_of(project)
    options = project.settings.solver_options
    found, spent = solver_status._first_running_point(
        built,
        "PU",
        forced={},
        links_forced={},
        open_valves=False,
        held_open=(),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
    )
    assert found is not None
    assert spent > 0
    assert found.solves > 0
    low, high = found.bracket
    grid = scanned_flows(SCAN_MISS)
    assert low in grid
    assert high in grid
    assert grid[grid.index(high) - 1] == low  # neighbours
    assert all(f(q) > 0.0 for q in grid[: grid.index(high)])  # the first crossing at the scan
    assert f(low) > 0.0 >= f(high)
    expected = brentq(f, low, high, xtol=1.0e-15)
    assert found.flow == pytest.approx(expected, rel=1e-6)
    assert found.flow > stable[0]  # not the first root: the scan's stated limit
    assert float(found.flows[built.pumps["PU"].link_index]) == found.flow


# --------------------------------------------------------------------------- the mechanism


class Searches:
    """Records every call of ``status._first_running_point`` (optionally substituted), the depth
    of calls within it, and the ``run_outer_loop`` calls its forced solves make."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        substitute: Callable[..., Any] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any], Any]] = []
        self.depth = 0
        self.nested = 0
        self.forced_solves: list[dict[str, Any]] = []
        real_search = solver_status._first_running_point
        real_loop = solver_status.run_outer_loop

        def search(built: Any, pump_id: str, **kwargs: Any) -> Any:
            if self.depth:
                self.nested += 1
            self.depth += 1
            try:
                out = (substitute or real_search)(built, pump_id, **kwargs)
            finally:
                self.depth -= 1
            self.calls.append((pump_id, kwargs, out))
            return out

        def loop(built: Any, **kwargs: Any) -> Any:
            if self.depth:
                self.forced_solves.append(kwargs)
            return real_loop(built, **kwargs)

        monkeypatch.setattr(solver_status, "_first_running_point", search)
        monkeypatch.setattr(solver_status, "run_outer_loop", loop)
        self.real_search = real_search


def nothing_found(*args: Any, **kwargs: Any) -> tuple[None, int]:
    return None, 0


SEARCHED = {
    "retry_two_maxima_s0.8": lambda: PumpLine(
        TWO_MAXIMA, H_R1 + 0.8 * 0.8 * 30.0, speed=0.8, l1=50.0, l2=100.0
    ).project(),
    "retry_hump": lambda: network(HUMP, 31.95, 2.0, 2.0),
    "zero_flow_station": lambda: parallel(TINY_RISE, DROOPING, H_R1 + 0.8 * 0.8 * 30.0, speed=0.8),
    "closed_tie_rl_48": lambda: network(RL_48, H_R1 + 0.8 * 0.8 * 30.0, 10.0, 20.0, speed=0.8),
}
"""Networks whose solve searches: two retried lines, a station converged with PA open at zero flow
on every kernel (the design review's par_ideal_tiny_rise_drooping_s0.8_off0), and a line converged
with PU closed at the tie on every kernel (the 1.6.6 review's rl_48, the closed tie's trigger)."""


@pytest.mark.parametrize("name", sorted(SEARCHED))
def test_with_the_search_finding_nothing_the_answer_is_1_6_6s_bit_for_bit(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Where the search finds no crossing (here substituted), the solve is 1.6.6's: flows, heads,
    statuses, counts and message equal ``run_outer_loop(search=False)``'s bit for bit."""
    project = SEARCHED[name]()
    plain = outer_loop(project, search=False)
    watch = Searches(monkeypatch, nothing_found)
    searched = outer_loop(project)
    assert watch.calls  # the premise: a search ran
    same_answer(searched, plain)
    assert not searched.searches


@pytest.mark.parametrize("name", sorted(SEARCHED))
def test_the_counts_include_every_forced_solve(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """A solve's counts include every Newton iteration of every inner solve, the search's forced
    solves included (every inner solve is counted, the 1.6.5 review's H2): the convergence message
    and OuterLoopResult give the sum over every call of the GGA solve, and the search reports the
    part its own solves spent."""
    project = SEARCHED[name]()
    real = solver_status.solve_gga
    ran: list[tuple[bool, int]] = []

    def counted(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        ran.append((bool(watch.depth), result.iterations))
        return result

    watch = Searches(monkeypatch)
    monkeypatch.setattr(solver_status, "solve_gga", counted)
    searched = outer_loop(project)
    [(pump_id, _, (found, spent))] = watch.calls
    assert found is not None
    assert searched.converged, searched.message
    assert searched.searches == {pump_id: found}
    assert spent == sum(n for inside, n in ran if inside) > 0  # the search's own solves
    assert searched.inner_iterations == sum(n for _, n in ran)
    assert f"converged: {searched.inner_iterations} Newton iterations" in searched.message
    assert found.solves == len(watch.forced_solves)


def test_a_search_run_that_does_not_converge_leaves_the_1_6_6_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chain (``run_outer_loop``): where a search found a crossing and the run from it does
    not converge, 1.6.6's loop runs with the search off and its answer stands, its counts those of
    both runs, the search's forced solves included. The two-maxima line at speed 0.8 (L1 50 m,
    L2 100 m, its static head the shutoff head): its retry is searched; with the crossing's flows
    given a reverse flow through PU, the run ends with the statuses oscillating."""
    project = SEARCHED["retry_two_maxima_s0.8"]()
    plain = outer_loop(project, search=False)
    assert plain.converged, plain.message

    def reverse(built: Any, pump_id: str, **kwargs: Any) -> Any:
        found, spent = watch.real_search(built, pump_id, **kwargs)
        assert found is not None
        flows = found.flows.copy()
        flows[built.pumps[pump_id].link_index] = -0.05
        return solver_status.FirstRunningPoint(
            found.flow, flows, found.bracket, found.solves
        ), spent

    watch = Searches(monkeypatch, reverse)
    real = solver_status._outer_loop
    runs: list[tuple[bool, bool, solver_status.OuterLoopResult]] = []

    def watched(built: Any, **kwargs: Any) -> solver_status.OuterLoopResult:
        outcome = real(built, **kwargs)
        if not watch.depth:  # the search's own forced solves are not the chain's runs
            runs.append((kwargs["searches"] is not None, kwargs["forwarded"] is not None, outcome))
        return outcome

    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    fallback = outer_loop(project)
    assert [(searching, forward) for searching, forward, _ in runs] == [(True, True), (False, True)]
    first, rerun = runs[0][2], runs[1][2]
    assert not first.converged
    assert "statuses oscillate between states already solved (components: PU)" in first.message
    assert first.searches  # the run that did not converge came from a crossing
    [(_, _, (_, spent))] = watch.calls
    assert first.inner_iterations > spent > 0
    assert fallback is rerun
    assert np.array_equal(fallback.gga.flows, plain.gga.flows)
    assert np.array_equal(fallback.gga.heads, plain.gga.heads)
    assert {c: k.status for c, k in fallback.controls.items()} == {
        c: k.status for c, k in plain.controls.items()
    }
    assert not fallback.searches
    inner = first.inner_iterations + plain.inner_iterations
    outer = first.outer_iterations + plain.outer_iterations
    assert (fallback.inner_iterations, fallback.outer_iterations) == (inner, outer)
    assert fallback.message == f"converged: {inner} Newton iterations in {outer} outer iteration(s)"


def test_searches_never_nest(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every forced solve of a search runs with the search off, so no search starts inside one."""
    watch = Searches(monkeypatch)
    state = solve_project(SEARCHED["retry_hump"]())
    assert state.converged
    assert watch.calls
    assert watch.forced_solves
    assert watch.nested == 0
    assert all(kwargs["search"] is False for kwargs in watch.forced_solves)


def test_no_search_for_two_retried_pumps_or_with_a_hold_in_the_same_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The retry is searched only where it retries one pump and no pump is held in the same step:
    with a hold, the search discarded the held pump's start (the design's v1 measured it), and two
    pumps retried at once keep 1.6.6's path. Two stations whose cycles decide such steps on every
    kernel (the 1.6.6 families' logs): par_ideal_slow_rise_drooping_s1.0_off0, which holds PB and
    retries PA in one step, and the sweep's tie_ideal_2, which retries PA and PB at once. A search
    at a retry runs before any further solve, so none may follow these steps directly."""
    events: list[tuple[str, Any]] = []
    real_nfp = solver_status._no_fixed_point
    real_gga = solver_status.solve_gga

    def nfp(*args: Any, **kwargs: Any) -> Any:
        hold, retry = real_nfp(*args, **kwargs)
        if hold or retry:
            events.append(("step", (tuple(hold), tuple(retry))))
        return hold, retry

    def solve(*args: Any, **kwargs: Any) -> Any:
        events.append(("solve", None))
        return real_gga(*args, **kwargs)

    def search(*args: Any, **kwargs: Any) -> Any:
        events.append(("search", args[1]))
        return real_search(*args, **kwargs)

    real_search = solver_status._first_running_point
    monkeypatch.setattr(solver_status, "_no_fixed_point", nfp)
    monkeypatch.setattr(solver_status, "solve_gga", solve)
    monkeypatch.setattr(solver_status, "_first_running_point", search)
    stations = {
        "hold_and_retry": parallel(SLOW_RISE, DROOPING, H_R1 + 30.0),
        "two_retries": parallel(
            tuple(zip((0.0, 0.01, 0.02, 0.03), (30.0, 31.2, 28.0, 20.0), strict=True)),
            tuple(zip((0.0, 0.01, 0.02, 0.03), (30.0, 31.5, 27.0, 18.0), strict=True)),
            32.0,
            lengths=(2, 5, 10, 20, 5, 2),
        ),
    }
    for name, project in stations.items():
        events.clear()
        solve_project(project)
        steps = [i for i, (kind, _) in enumerate(events) if kind == "step"]
        wanted = {
            "hold_and_retry": lambda hold, retry: bool(hold) and bool(retry),
            "two_retries": lambda hold, retry: len(retry) == 2,
        }[name]
        decided = [i for i in steps if wanted(*events[i][1])]
        assert decided, (name, [events[i][1] for i in steps])  # the premise
        for i in decided:
            assert events[i + 1][0] == "solve", (name, events[i : i + 2])

    # The positive case: one pump retried with no hold is searched at once (and the hump line's
    # pump is then held running at its first crossing, a later step).
    events.clear()
    solve_project(SEARCHED["retry_hump"]())
    [step] = [i for i, (kind, e) in enumerate(events) if kind == "step" and e[1]]
    assert events[step][1] == ((), ("PU",))
    assert events[step + 1] == ("search", "PU")


def test_the_callers_forced_flows_links_and_valves_reach_the_forced_solves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A search inside a system-curve or group-curve solve solves the caller's problem: every
    forced solve gets the caller's forced flows (with the searched pump's own), forced links, open
    valves and held-open valves (the design review found the prototype dropped the valves). Three
    separate lines: PA, the two-maxima tie line at speed 0.8 (L1 50 m, L2 100 m), retried and
    searched; PB on the drooping curve to a 25 m rise through an FCV, forced at 0.01 m³/s as for a
    point of its system curve, the FCV held open as at a switch; and a pipe between two
    reservoirs carrying a forced link flow, as a pump station's virtual link."""
    s = 0.8
    components: list[Any] = [
        reservoir("RS1", 0.0, H_R1),
        pump_component("PA", 0.0, "CA", speed=s),
        reservoir("RD1", 0.0, H_R1 + s * s * 30.0),
        reservoir("RS2", 0.0, H_R1),
        pump_component("PB", 0.0, "CB"),
        control_valve("FV", 0.0, "fcv", 0.02),
        reservoir("RD2", 0.0, H_R1 + 25.0),
        reservoir("RS3", 0.0, 10.0),
        reservoir("RD3", 0.0, 5.0),
    ]
    connections = [
        Line(D, 50.0).connect("LS1", "RS1:port_1", "PA:suction"),
        Line(D, 100.0).connect("LD1", "PA:discharge", "RD1:port_1"),
        Line(D, 10.0).connect("LS2", "RS2:port_1", "PB:suction"),
        Line(D, 10.0).connect("LV2", "PB:discharge", "FV:inlet"),
        Line(D, 10.0).connect("LD2", "FV:outlet", "RD2:port_1"),
        Line(D, 10.0).connect("LL3", "RS3:port_1", "RD3:port_1"),
    ]
    project = make_project(
        "three-lines",
        "A searched pump beside a forced pump, a held-open FCV and a forced link (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[pump_curve("CA", TWO_MAXIMA), pump_curve("CB", DROOPING)],
    )
    built = built_of(project)
    [link] = [i for i, k in enumerate(built.network.links) if k.key == "LL3"]
    forced = {"PB": 0.01}
    links = {link: 0.004}
    watch = Searches(monkeypatch)
    options = project.settings.solver_options
    outcome = solver_status.run_outer_loop(
        built,
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=forced,
        open_valves=True,
        held_open=("FV",),
        forced_links=links,
    )
    assert outcome.converged, outcome.message
    [(pump_id, kwargs, (found, _))] = watch.calls
    assert pump_id == "PA"
    assert found is not None
    assert kwargs["forced"] == forced
    assert kwargs["links_forced"] == links
    assert kwargs["open_valves"] is True
    assert tuple(kwargs["held_open"]) == ("FV",)
    assert watch.forced_solves
    for solve in watch.forced_solves:
        assert {k: v for k, v in solve["forced_flows"].items() if k != "PA"} == forced
        assert set(solve["forced_flows"]) == {"PA", "PB"}
        assert solve["forced_links"] == links
        assert solve["open_valves"] is True
        assert tuple(solve["held_open"]) == ("FV",)
    assert float(outcome.gga.flows[built.pumps["PB"].link_index]) == pytest.approx(0.01, 1e-12)
    assert float(outcome.gga.flows[link]) == pytest.approx(0.004, rel=1e-12)
    scaled = tuple((s * q, s * s * h) for q, h in TWO_MAXIMA)
    [q] = first_stable_roots(scaled, H_R1 + s * s * 30.0, (50.0, 100.0))
    assert pump_flow(outcome, "PA") == pytest.approx(q, rel=1e-9)


def test_a_speed_controlled_pump_at_the_tie_is_never_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Speed-controlled pumps (CLAUDE.md D11) keep their own rules: never retried, never
    searched."""
    from opensolve_pipe.models.components import PumpControl

    watch = Searches(monkeypatch)
    control = PumpControl(mode="flow", setpoint=0.012, min_speed=0.5)
    for points in (TWO_MAXIMA, HUMP):
        solve_project(PumpLine(points, TIE, control=control).project())
    assert not watch.calls


# --------------------------------------------------------------------------- traceability


def test_the_trace_and_the_methods_say_where_the_search_started_the_pump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: the searched pump's trace gives the bracket, the crossing and the number of
    solves, worded as the first crossing at the scanned flows (never an unqualified 'first running
    point'); the methods summary has a Pumps item, citing D9, only in a solve where a search
    started a pump."""
    watch = Searches(monkeypatch)
    state = solve_project(SEARCHED["retry_hump"]())
    assert state.converged
    [(_, _, (found, _))] = watch.calls
    assert found is not None
    low, high = found.bracket
    [note] = [n for n in state.trace.elements["PU"].notes if "first crossing" in n]
    assert (
        "the first crossing at the scanned flows: the curve's points and four equal parts of each "
        "rising piece"
    ) in note
    assert f"between Q = {low:.10g} m³/s and Q = {high:.10g} m³/s" in note
    assert f"at Q = {found.flow:.10g} m³/s" in note
    assert f"in {found.solves} solves at fixed flows" in note
    assert "CLAUDE.md D9" in note
    assert "status._first_running_point" in note
    assert "first running point" not in note
    assert not note.startswith("Closed at the tie")  # a retry, not the closed tie
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    [item] = [i for i in section.items if "first crossing" in i]
    assert "(this solve: PU)" in item
    assert (
        "the first crossing at the scanned flows: the curve's points and four equal parts of each "
        "rising piece"
    ) in item
    assert "first running point" not in item
    assert any("decision D9" in r for r in section.references)

    plain = solve_project(PumpLine(DROOPING, 30.0).project())  # running within its shutoff head
    assert plain.converged
    [section] = [s for s in plain.trace.methods.sections if s.title == "Pumps"]
    assert not any("first crossing" in i for i in section.items)
    assert not any("decision D9" in r for r in section.references)
    assert not any("first crossing" in n for n in plain.trace.elements["PU"].notes)


AFTER_THE_CROSSING = "From there the solve ended with the pump not running, in the state above."
"""The trace note's last sentence where a searched pump does not run in the answer."""


def test_the_note_says_where_a_searched_pump_ends_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: where a pump's open state started from the first crossing and the solve
    from there ended with the pump not running, the note says so after the crossing, so that the
    crossing does not read as its running point. The design review's zero-flow station (PA on a
    curve that rises to 30.05 m beside PB on a drooping one, at speed 0.8 and the tie): PA
    converged open at zero flow, was searched, and the station ends with PB running and PA held
    at no flow (which station state is reported is the owner's question, proposal §8 A-3). A
    searched pump that runs (the hump line's) has no such sentence."""
    watch = Searches(monkeypatch)
    state = solve_project(SEARCHED["zero_flow_station"]())
    assert state.converged, state.convergence.message
    [(pump_id, _, (found, _))] = watch.calls
    assert (pump_id, found is not None) == ("PA", True)
    assert state.pump_results["PA"].status == "no_flow"  # the premise
    assert state.pump_results["PB"].status == "running"
    [note] = [n for n in state.trace.elements["PA"].notes if "first crossing" in n]
    assert note.endswith(f"(status._first_running_point). {AFTER_THE_CROSSING}")
    [held] = [n for n in state.trace.elements["PA"].notes if n.startswith("Held at no flow")]
    notes = state.trace.elements["PA"].notes
    assert notes.index(held) < notes.index(note)  # 'the state above'

    running = solve_project(SEARCHED["retry_hump"]())
    assert running.pump_results["PU"].status == "running"
    [note] = [n for n in running.trace.elements["PU"].notes if "first crossing" in n]
    assert note.endswith("(status._first_running_point).")
    assert AFTER_THE_CROSSING not in note


def test_the_trace_and_the_methods_say_where_a_closed_tie_was_reopened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: a pump re-opened at the closed tie states the inequality that made it a tie,
    with the head across it closed and its shutoff head, and that it was re-opened, before the
    crossing it started from; the methods item names the closed tie's trigger with its band. The
    1.6.6 review's rl_48 at the tie (speed 0.8, 10 m + 20 m pipes): converged closed at no flow on
    1.6.6 and on 1.6.7's first two triggers with either kernels, now at its first stable root."""
    project = SEARCHED["closed_tie_rl_48"]()
    s = CLOSED_TIE_SPEED
    shutoff = s * s * 30.0
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert set(outcome.searches) == {"PU"}
    [(pump_id, gain)] = outcome.closed_ties.items()
    assert pump_id == "PU"
    assert 0.0 < gain - shutoff <= 1.0e-9  # closed by its rule, within the band
    watch = Searches(monkeypatch)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    [(_, _, (found, _))] = watch.calls
    assert found is not None
    pump = state.pump_results["PU"]
    assert pump.status == "running"
    [first] = first_stable_roots(scaled(RL_48, s), H_R1 + shutoff, (10.0, 20.0))[:1]
    assert pump.operating_flow == pytest.approx(first, rel=1e-9)
    [note] = [n for n in state.trace.elements["PU"].notes if "first crossing" in n]
    assert note.startswith(
        "Closed at the tie: the head across it closed was within round-off of its shutoff head, "
        f"|EGL_d − EGL_s − s² H₀(0)| = {gain - shutoff:.10g} m ≤ max(8 ulp of s² H₀(0), 1e-09 m) "
        f"= 1e-09 m (EGL_d − EGL_s = {gain:.10g} m, s² H₀(0) = {shutoff:.10g} m), so whether its "
        "rule re-opened it, EGL_d − EGL_s ≤ s² H₀(0), was decided by the linear solve's last bits; "
        "it was re-opened (method 1.6.7). Its open state was solved from the first crossing at the "
        "scanned flows"
    )
    low, high = found.bracket
    assert f"between Q = {low:.10g} m³/s and Q = {high:.10g} m³/s" in note
    assert f"at Q = {found.flow:.10g} m³/s" in note
    assert "first running point" not in note
    [section] = [i for i in state.trace.methods.sections if i.title == "Pumps"]
    [item] = [i for i in section.items if "first crossing" in i]
    assert (
        "or, with no such pump, converged closed with the head across it within round-off of its "
        "shutoff head, |EGL_d − EGL_s − s² H₀(0)| ≤ max(8 ulp of s² H₀(0), 1e-09 m), the only such "
        "pump, and re-opened (whether its rule re-opened it was decided by the linear solve's last "
        "bits)"
    ) in item
    assert "(this solve: PU)" in item
    assert "first running point" not in item
