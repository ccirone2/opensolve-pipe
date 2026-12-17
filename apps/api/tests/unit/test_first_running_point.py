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

import functools
import json
import math
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from itertools import count, pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fluids import constants as fluids_constants
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.builder import BuiltNetwork, build_network
from opensolve_pipe.services.solver.gga import ENERGY_ROUNDOFF, BridgeSteps
from opensolve_pipe.services.solver.status import Status
from opensolve_pipe.services.solver.trace import _apart_at_ten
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
HALVE = ((0.0, 30.0), (0.04, 30.1), (0.08, 20.0))
"""The review of slice A's curve that rises slowly at zero flow (ADVERSARIAL-1): SciPy's PCHIP
slope at Q = 0 is 3 × (30.1 − 30) / 0.04 = 7.5 m per m³/s (its end-slope limit), and the curve is
concave on its first piece, so at the tie on 100 m + 200 m pipes, whose laminar slope is
128 μ L / (π ρ g D⁴) = 12.49 m per m³/s, zero flow is the balance the pump keeps and m < 0 at
every flow the search halves toward."""
T_7_1 = ((0.0, 19.7), (0.01, 21.01), (0.02, 15.14), (0.03, 19.86), (0.04, 0.59))
"""The review of slice A's random tie line t_7_1 (CORRECTNESS-1): heads at 0 to 0.04 m³/s."""
T_7_1_LEVELS = (5.711, 25.411)
"""m: R1 and R2 of t_7_1, typed so that R2 − R1 is the 19.7 m shutoff head; as doubles the
difference is 19.700000000000003 m."""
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
    h1: float = H_R1,
) -> Project:
    """The pump line R1 (``h1``, 2 m by default) → L1 → PU → L2 → R2 (``PumpLine``), PU at
    ``speed``, with a Crane ladder beside it."""
    curve = tuple((float(q), float(h)) for q, h in points)
    line = PumpLine(curve, h2, speed=speed, l1=l1, l2=l2).project()
    if h1 != H_R1:
        components = [
            c.model_copy(update={"liquid_level": h1}) if c.id == "R1" else c
            for c in line.components
        ]
        line = line.model_copy(update={"components": components})
    return ladder(line, rungs) if rungs else line


def parallel(
    curve_a: Sequence[tuple[float, float]],
    curve_b: Sequence[tuple[float, float]],
    h2: float,
    speed: float = 1.0,
    lengths: tuple[float, ...] = (10, 10, 10, 10, 10, 20),
    tee: str = "ideal",
) -> Project:
    """Two pumps in parallel between ideal tees, or Crane tees (``tee`` "crane"), the 1.6.6
    review's families.parallel."""

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [custom_pipe(D, length, ROUGHNESS)])

    junction = crane_tee if tee == "crane" else ideal_tee
    components = [
        reservoir("R1", 0.0, H_R1, nominal_size=D),
        junction("T1", 0.0, nominal_size=D),
        pump_component("PA", 0.0, "CA", speed=speed, nominal_size=D),
        pump_component("PB", 0.0, "CB", speed=speed, nominal_size=D),
        junction("T2", 0.0, nominal_size=D),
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


def series(
    curve_a: Sequence[tuple[float, float]], curve_b: Sequence[tuple[float, float]], h2: float
) -> Project:
    """Two pumps in series, R1 (2 m) → L1 10 m → PA → LM 5 m → PB → L2 20 m → R2 (the 1.6.6
    review's families.series)."""

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [custom_pipe(D, length, ROUGHNESS)])

    components = [
        reservoir("R1", 0.0, H_R1, nominal_size=D),
        pump_component("PA", 0.0, "CA", nominal_size=D),
        pump_component("PB", 0.0, "CB", nominal_size=D),
        reservoir("R2", 0.0, h2, nominal_size=D),
    ]
    connections = [
        pipe("L1", "R1:port_1", "PA:suction", 10.0),
        pipe("LM", "PA:discharge", "PB:suction", 5.0),
        pipe("L2", "PB:discharge", "R2:port_1", 20.0),
    ]
    return make_project(
        "series",
        "Two pumps in series (test input)",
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
(H_R1 + 0.8 × 0.8 × 30 m = 21.200000000000003 m as doubles: the static head equals the shutoff
head s² H₀(0) as the solver computes it, 0.8 × 0.8 × 30 m = 19.200000000000003 m; typed as 21.2 m,
19.2 m as doubles, it is 3.6e-15 m below it, and 1.6.6 ran rl_110 at 0.02463 m³/s with either
kernels), and their first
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
    """A pump closed at the tie, the head across it within the closed tie's band of its shutoff
    head, here by round-off: whether its rule re-opens it (EGL_d − EGL_s ≤ s² H₀(0)) is decided
    by the linear solve's last bits, so it is re-opened from the first crossing of its own head
    balance (the closed tie's trigger, proposal solver-limits.md §4 T3). Each reaches its first
    stable root with either kernels, the flows bit for bit the same."""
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
    shutoff head is held at no flow. The closed tie's band, max(8 ulp of the shutoff head, 1e-9
    m), holds round-off and genuine offsets below 1e-9 m only (D9), so this genuine offset is no
    tie: the two-maxima line on 2 m + 2 m pipes with R2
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


def test_the_closed_tie_band_holds_round_off_and_offsets_below_a_nanometre() -> None:
    """The closed tie's band, max(8 ulp of the shutoff head, 1e-9 m) (status.closed_tie_band, as
    measured): 1e-9 m at the families' shutoff heads (8 ulp of 30 m is 2.8e-14 m), 8 ulp where the
    shutoff head is so large that 8 of its ulps exceed 1e-9 m. Inside it: the measured ties, up to
    28 ulp of a 30 m shutoff head (a series pump), and 19.200000000000017 m against 19.2 m (the
    random lines), round-off all, and a genuine offset below 1e-9 m, which counts as a tie too
    (D9). Outside: the smallest genuine offset in the families, 1e-6 m, and a gain its rule did
    not see (NaN beside a closed-off section) or could not hold (infinite). (Named so since the
    records review of the solver limits, R-13: as "…_is_round_off" it said less than D9.)"""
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


def test_a_closed_tie_of_typed_levels_reaches_the_first_running_point_whatever_the_kernels() -> (
    None
):
    """The review of slice A (CORRECTNESS-1, t_7_1): R1 at 5.711 m and R2 at 25.411 m, the curve
    19.7, 21.01, 15.14, 19.86 and 0.59 m at 0 to 0.04 m³/s, on 2 m + 100 m pipes. The static rise
    typed is the 19.7 m shutoff head, but as doubles R2 − R1 is 19.700000000000003 m, 3.6e-15 m
    above it and inside the closed tie's band: the inputs' rounding, the same in every solve and
    with every kernel, keeps the pump's rule from re-opening it (EGL_d − EGL_s ≤ s² H₀(0)). As
    first built, the closed tie's trigger re-opened it from its first crossing, its rule closed it
    there by its head (above s² H₀(0) + Htol), kept it closed at the same gain, and the solve
    ended at no flow with either kernels, as on 1.6.6. A pump re-opened at the closed tie now has
    its rule re-open it within the band for the rest of the run (``status._update_controls``'s
    ``tied``), so the cycle it enters is a hold, as at an exact tie, and it runs at its first
    crossing, its first stable root, with either kernels, bit for bit."""
    h1, h2 = T_7_1_LEVELS
    rise = h2 - h1
    assert 0.0 < rise - 19.7 <= solver_status.closed_tie_band(19.7)  # the premise
    stable = first_stable_roots(T_7_1, H_R1 + rise, (2.0, 100.0))
    assert stable[0] == pytest.approx(0.00884987, rel=1e-6)
    spec = {"points": T_7_1, "h2": h2, "l1": 2.0, "l2": 100.0, "h1": h1}
    flows = on_every_kernel(spec, stable[0])
    assert len(set(flows.values())) == 1, flows  # bit for bit


def test_a_typed_level_a_micrometre_above_the_tie_stays_at_no_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CS-2 (CLAUDE.md D9) with the closed tie's re-opening kept: t_7_1 with R2 1e-6 m higher,
    a genuine offset, is no tie; its pump is not searched and stays at no flow."""
    h1, h2 = T_7_1_LEVELS
    watch = Searches(monkeypatch)
    state = solve_project(network(T_7_1, h2 + 1.0e-6, 2.0, 100.0, h1=h1))
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert (pump.status, pump.operating_flow) == ("no_flow", 0.0)
    assert not watch.calls
    assert not any(n.startswith("Closed at the tie") for n in state.trace.elements["PU"].notes)


BAND_WORDS = (
    "a band that holds the round-off of the inputs and of the linear solve, and genuine offsets "
    "below 1e-09 m too, so whether its rule re-opened it, EGL_d − EGL_s ≤ s² H₀(0), may have "
    "been decided by that round-off. It was re-opened, and for the rest of the solve its rule "
    "re-opens it at a head within the band (method 1.6.7). "
)
"""The closed-tie note's words on the band (``trace._first_crossing_note``)."""


def test_a_pump_reopened_at_the_closed_tie_is_held_at_its_crossing_and_the_trace_says_why() -> None:
    """CLAUDE.md D10, t_7_1: the pump re-opened at the closed tie is held running at its crossing
    (``status._no_fixed_point``: its rule closes it by its head and re-opens it within the band).
    The held note gives its closed state's head within the band, not 'EGL_d − EGL_s ≤ s² H₀(0)'
    (false by 3.6e-15 m), and the closed-tie note says the band holds the inputs' round-off as
    well as the linear solve's, not that the linear solve's last bits decided it (the review of
    slice A, CORRECTNESS-1: the inputs' doubles decided it)."""
    h1, h2 = T_7_1_LEVELS
    project = network(T_7_1, h2, 2.0, 100.0, h1=h1)
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert set(outcome.held_pumps) == {"PU"}
    [(pump_id, gain)] = outcome.closed_ties.items()
    assert (pump_id, gain) == ("PU", h2 - h1)
    closed = outcome.held_pumps["PU"].closed_head
    assert closed is not None
    assert 0.0 < closed - 19.7 <= 1.0e-9
    assert closed == h2 - h1  # the static head, at zero flow
    state = solve_project(project)
    assert state.converged, state.convergence.message
    assert state.pump_results["PU"].status == "running"
    notes = state.trace.elements["PU"].notes
    [running] = [n for n in notes if n.startswith("Running above its shutoff head")]
    assert (
        "closed, with every other element's status as solved, the head across it at zero flow is "
        "within the closed tie's band about its shutoff head, |EGL_d − EGL_s − s² H₀(0)| = "
        f"{closed - 19.7:.10g} m ≤ max(8 ulp of s² H₀(0), 1e-09 m) = 1e-09 m (EGL_d − EGL_s = "
        "19.700000000000003 m, s² H₀(0) = 19.7 m), within which its rule re-opens it, re-opened "
        "at the closed tie (method 1.6.7)"
    ) in running  # the two heads printed apart (the merge review's nit; F3 of its fixes' review)
    assert f"EGL_d − EGL_s = {closed:.10g} m ≤ s² H₀(0)" not in running
    [note] = [n for n in notes if n.startswith("Closed at the tie")]
    assert BAND_WORDS in note
    assert "was decided by the linear solve's last bits" not in note
    assert AFTER_THE_CROSSING not in note  # it runs


def test_a_closed_tie_in_a_run_taking_bridge_steps_is_decided_by_the_band_not_round_off() -> None:
    """Slices A and C together (proposal solver-limits.md §4 T3 and §5 SB-1): in a run taking
    bridge steps every status rule is checked against the round-off r of the EGLs at its element's
    ends, 4ε times the larger of them, and the first decision of each element made within it is
    recorded, so that a run again with bridge steps whose answer rests on one does not stand
    (``status._note_unresolved``; ``_bridge_rerun``'s 'unresolved'). A closed pump at the closed
    tie is decided by its rule with the tie decided (``status._closed_tie_rule``), which re-opens
    it within the closed tie's band about its shutoff head, held in 'tied' for the rest of the run
    and at the very test the closed tie's trigger reads; the check reads that rule. On t_7_1 the
    pump's own rule sees 25.411 − 5.711 = 19.700000000000003 m across it, one ulp above its 19.7 m
    shutoff head, within r (about 2.26e-14 m); with the tie decided it re-opens there, and at
    every head moved by r, the band's edge lying 1e-9 m above. So nothing is recorded, and the run
    itself is unchanged: with no singular step it converges with the pump held at its crossing, as
    without bridge steps, bit for bit.

    This replaces the merge's pinned test, which asserted the opposite contract with the same
    assertions (the pump recorded as decided within round-off, ±2.26e-14 m, from its own rule), so
    that a run again resting on a closed tie could never stand (the merge review of slices A and
    C, finding 1: tie_connected.py's network at Cv 1e-6 ended not converged though its run again
    converged). Every other assertion is kept; the record is asserted empty, and both rules'
    premises are asserted at every moved head."""
    h1, h2 = T_7_1_LEVELS
    r = ENERGY_ROUNDOFF * max(abs(h1), abs(h2))
    own = functools.partial(solver_status._fixed_speed_rule, Status.CLOSED, 0.0, 19.7, None)
    tied = functools.partial(solver_status._closed_tie_rule, own, 19.7)
    moved = ((h2 - r, h1), (h2 + r, h1), (h2, h1 - r), (h2, h1 + r))
    assert own(h2, h1) is Status.CLOSED  # the premise: its own rule is decided within round-off
    assert own(h2 - r, h1) is Status.OPEN
    assert all(tied(a, b) is Status.OPEN for a, b in [(h2, h1), *moved])  # the tie's is not
    project = network(T_7_1, h2, 2.0, 100.0, h1=h1)
    plain = outer_loop(project)
    steps = BridgeSteps(take=True)
    bridged = outer_loop(project, bridges=steps)
    assert bridged.converged, bridged.message
    assert set(bridged.closed_ties) == {"PU"}
    assert set(bridged.held_pumps) == {"PU"}  # its rule closed it at its crossing: the tie held
    same_answer(plain, bridged)
    assert (steps.available, steps.taken) == (0, 0)  # no singular step: the same solves
    assert steps.unresolved == []


def test_the_closed_tie_notes_print_the_two_heads_apart() -> None:
    """The merge review of slices A and C (a nit; CLAUDE.md D10): the closed tie's notes give the
    head across the pump closed and its shutoff head side by side. At 10 significant digits, the
    two-maxima line 1e-10 m above the tie read 'EGL_d − EGL_s = 30 m, s² H₀(0) = 30 m', and t_7_1
    '19.7 m' twice, two heads that differ (the band's own inequality printed their difference).
    Where the two print alike at 10 digits and are not the same double, both print at the fewest
    more digits at which they differ (17 tell any two doubles apart), each in its shortest form
    that reads back as the same double where that is shorter and the two still differ (the review
    of the merge review's fixes, F3: '19.699999999999999 m', the 17-digit decimal of the double
    19.7, read as below the 19.7 m the curve gives): '30.0000000001 m' and '30 m'; t_7_1's, one
    ulp apart, '19.700000000000003 m' and '19.7 m'. Two heads that differ at 10 digits print as
    before."""
    h2 = TIE + 1.0e-10
    project = network(TWO_MAXIMA, h2, 2.0, 2.0)
    gain = outer_loop(project).closed_ties["PU"]
    assert f"{gain:.10g}" == "30"  # the premise: alike at 10 digits ...
    assert gain != 30.0  # ... and not the same double
    state = solve_project(project)
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("Closed at the tie")]
    assert "(EGL_d − EGL_s = 30.0000000001 m, s² H₀(0) = 30 m)" in note
    assert "EGL_d − EGL_s = 30 m" not in note

    lo, hi = T_7_1_LEVELS
    state = solve_project(network(T_7_1, hi, 2.0, 100.0, h1=lo))
    heads = "(EGL_d − EGL_s = 19.700000000000003 m, s² H₀(0) = 19.7 m)"
    notes = state.trace.elements["PU"].notes
    [note] = [n for n in notes if n.startswith("Closed at the tie")]
    [running] = [n for n in notes if n.startswith("Running above its shutoff head")]
    assert heads in note
    assert heads in running
    assert "EGL_d − EGL_s = 19.7 m" not in note + running

    words = _apart_at_ten
    assert words(30.000000000100002, 30.0) == ("30.0000000001", "30")
    assert words(19.700000000000003, 19.7) == ("19.700000000000003", "19.7")
    assert words(19.7, 19.700000000000003) == ("19.7", "19.700000000000003")
    assert words(19.20000000000001, 19.2) == ("19.20000000000001", "19.2")
    assert words(30.000000000000004, 30.0) == ("30.000000000000004", "30")  # '30' over '30.0'
    assert "19.699999999999999" not in note + running
    assert words(19.2, 19.2) == ("19.2", "19.2")  # the same double: as before
    assert words(21.00800697123, 19.7) == ("21.00800697", "19.7")  # apart at 10 digits


def apart(a: float, b: float) -> tuple[str, str]:
    """Two heads as the closed tie's notes print them (the merge review's nit): at 10 significant
    digits, or, where those print alike and the doubles differ, at the fewest more that print them
    apart (17 always do), each in its shortest round-trip form (``repr``) where that is shorter
    and the two still differ (F3 of the review of its fixes)."""
    digits = next((d for d in range(10, 18) if f"{a:.{d}g}" != f"{b:.{d}g}"), 10)
    shown = f"{a:.{digits}g}", f"{b:.{digits}g}"
    if digits == 10:
        return shown
    short = tuple(
        repr(x) if len(repr(x)) < len(text) else text for x, text in zip((a, b), shown, strict=True)
    )
    return (short[0], short[1]) if short[0] != short[1] else shown


def test_a_genuine_offset_inside_the_closed_tie_band_counts_as_a_tie() -> None:
    """status.closed_tie_band: a genuine offset below 1e-9 m counts as a tie. The two-maxima line
    on 2 m + 2 m pipes with R2 1e-10 m above the tie (about 28,000 ulp of 30 m; the review of
    slice A, ADVERSARIAL-4): its closed pump is re-opened at the closed tie and, its rule
    re-opening it within the band for the rest of the solve, runs at its first crossing. As first
    built, its rule closed it again there, it ended at no flow, and its note said the linear
    solve's last bits had decided what its inputs decided."""
    h2 = TIE + 1.0e-10
    state = solve_project(network(TWO_MAXIMA, h2, 2.0, 2.0))
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    first = first_stable_roots(TWO_MAXIMA, h2, (2.0, 2.0))[0]
    assert pump.status == "running"
    assert pump.operating_flow == pytest.approx(first, rel=1e-9)
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("Closed at the tie")]
    assert BAND_WORDS in note
    assert "was decided by the linear solve's last bits" not in note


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


CLOSED_OFF = {
    "off0": H_R1 + 30.0,
    "off-0.1": H_R1 + 30.0 - 0.1,
}
"""The 1.6.6 review's par_crane_rising_drooping_s1.0_off0 and its off −0.1 variant: PA on the
rising curve beside PB on the drooping one between Crane tees, R2 at the 30 m shutoff head and
0.1 m below it."""


def search_names(item: str) -> list[str]:
    """The pumps a methods item names in its '(this solve: …)'."""
    return (
        []
        if "(this solve: " not in item
        else re.findall(r"\bP[AB]\b", item.split("(this solve: ")[1])
    )


@pytest.mark.parametrize("case", sorted(CLOSED_OFF))
def test_a_pump_closed_off_at_zero_flow_is_not_searched(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """The second trigger (an open pump at zero flow on a curve that rises there) is a tie: the
    head the network puts across the pump equals its shutoff head. A pump in a section closed
    off from every reservoir and reference node has no head across it (ISOLATED_SECTION), and
    is not counted (``status._boundary_head_across``): on 1.6.7 as first built, the solve here
    converged with PA open at zero flow between the two Crane tees' legs held at zero flow, and
    searched it (the slice's family measurement: 39 such searches; at off −0.1 one cost about
    1,000 Newton iterations and found nothing), and the answer came back to 1.6.6's with a methods
    item naming PA, which has no result; elsewhere in the family (off −0.01, speed 0.8) its
    answer differed from 1.6.6's in the last bits or by a flag on PA (measured). Now no search runs
    on PA and nothing names it. The answer's statuses (``run_outer_loop(search=False)``), its
    reported flows and its flags are 1.6.6's bit for bit (the run with the search finding
    nothing); at off −0.1, where no search runs, so is every reported result. At off 0, PA no
    longer blocks the third trigger: PB, closed at the tie, is searched and re-opened. As the
    guard was first built its rule closed it again within the band and the solve returned to
    1.6.6's state; with the tie's decision kept for the rest of the run (the review of slice A,
    CORRECTNESS-1) PB is held running at its first crossing, the rest of the answer's statuses
    and PA's flags 1.6.6's."""
    project = parallel(SHAPES["rising"], DROOPING, CLOSED_OFF[case], tee="crane")
    built = built_of(project)
    plain = outer_loop(project, search=False)
    assert plain.converged, plain.message
    # The premise: the answer has PA open at zero flow, both its sides closed off (no head).
    pa = built.pumps["PA"]
    ports = [built.network.node_index[pa.suction], built.network.node_index[pa.discharge]]
    assert plain.controls["PA"].status is solver_status.Status.OPEN
    assert pump_flow(plain, "PA") == 0.0
    assert set(ports) <= set(plain.gga.isolated_nodes)
    assert all(math.isnan(float(plain.gga.heads[v])) for v in ports)

    watch = Searches(monkeypatch)
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert "PA" not in [pump_id for pump_id, _, _ in watch.calls]
    assert "PA" not in outcome.searches
    assert "PA" not in outcome.missed
    assert set(outcome.searches) == ({"PB"} if case == "off0" else set())
    assert set(outcome.closed_ties) == set(outcome.searches)  # PB closed at the tie (T3)
    statuses = {c: k.status for c, k in plain.controls.items()}
    if case == "off0":  # PB re-opened at the closed tie keeps the tie decided: held running
        assert statuses["PB"] is solver_status.Status.CLOSED  # 1.6.6's
        statuses["PB"] = solver_status.Status.OPEN
        assert set(outcome.held_pumps) == {"PB"}
    assert {c: k.status for c, k in outcome.controls.items()} == statuses

    def answer(state: Any) -> Any:
        return (
            {p: (r.status, r.operating_flow) for p, r in state.pump_results.items()},
            {c: r.flow for c, r in state.link_results.items()},
            sorted((f.code, f.component_id) for f in state.flags),
        )

    state = solve_project(project)
    assert state.converged, state.convergence.message
    monkeypatch.setattr(solver_status, "_first_running_point", nothing_found)
    old = solve_project(project)  # 1.6.6's loop's own run, bit for bit
    if case == "off0":  # PB runs at its crossing where 1.6.6 held it at no flow
        assert (old.pump_results["PB"].status, old.pump_results["PB"].operating_flow) == (
            "no_flow",
            0.0,
        )
        pb = state.pump_results["PB"]
        assert pb.status == "running"
        assert pb.operating_flow == pytest.approx(outcome.searches["PB"].flow, rel=1e-6)
        assert set(state.pump_results) == set(old.pump_results) == {"PB"}
        assert [f for f in answer(old)[2] if f != ("PUMP_FLOW_REVERSAL", "PB")] == answer(state)[2]
    else:
        assert answer(state) == answer(old)
    if not outcome.searches:  # no search ran: every reported result is 1.6.6's, bit for bit
        results = {"node_results", "link_results", "pump_results", "branch_results", "flags"}
        assert state.model_dump_json(include=results) == old.model_dump_json(include=results)
    assert any(f.code == "ISOLATED_SECTION" and f.component_id == "PA" for f in state.flags)
    assert "PA" not in state.pump_results
    notes = state.trace.elements["PA"].notes if "PA" in state.trace.elements else []
    assert not any("first crossing" in n for n in notes)
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    assert not any("PA" in search_names(i) for i in section.items if "first crossing" in i)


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
    # ... which opens with its trigger (the review of slice A, TRACEABILITY-3)
    assert note.startswith(f"{RETRIED}Its open state was solved from the first crossing")
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    [item] = [i for i in section.items if "first crossing" in i]
    assert "(this solve: PU (retried alone))" in item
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


RETRIED = (
    "Retried alone, no pump held in that step: its rule closed it on reverse flow alone in a cycle "
    "and re-opened it (status._no_fixed_point). "
)
"""The opening of a searched pump's note where the search was made at its retry (the first
trigger; the review of slice A, TRACEABILITY-3)."""


def zero_flow_words(q: float) -> str:
    """The opening of a searched pump's note where the search was made at convergence with it
    open at zero flow (the second trigger)."""
    return (
        f"Converged open at zero flow, |Q| = {abs(q):.10g} m³/s ≤ Qtol = 1e-08 m³/s, on a curve "
        "that rises there, so that zero flow may be a balance it does not keep (CLAUDE.md D9). "
    )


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
    # The note opens with why PA was searched: it converged open at zero flow, the flow it
    # converged at given (the second trigger; the review of slice A, TRACEABILITY-3).
    trigger = outer_loop(SEARCHED["zero_flow_station"]()).triggers["PA"]
    assert trigger.kind == "zero_flow"
    assert abs(trigger.flow) <= solver_status.QTOL
    assert note.startswith(
        f"{zero_flow_words(trigger.flow)}Its open state was solved from the first crossing"
    )
    [item] = [i for i in pumps_section(state).items if "had its open state solved from" in i]
    assert "(this solve: PA (open at zero flow))" in item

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
        "Closed at the tie: the head across it closed was within the closed tie's band about its "
        f"shutoff head, |EGL_d − EGL_s − s² H₀(0)| = {gain - shutoff:.10g} m ≤ max(8 ulp of "
        f"s² H₀(0), 1e-09 m) = 1e-09 m (EGL_d − EGL_s = {apart(gain, shutoff)[0]} m, s² H₀(0) = "
        f"{apart(gain, shutoff)[1]} m), {BAND_WORDS}Its open state was solved from the first "
        "crossing at the scanned flows"
    )
    assert apart(gain, shutoff) == ("19.20000000000001", "19.2")  # 10 digits read 19.2 twice
    low, high = found.bracket
    assert f"between Q = {low:.10g} m³/s and Q = {high:.10g} m³/s" in note
    assert f"at Q = {found.flow:.10g} m³/s" in note
    assert "first running point" not in note
    [section] = [i for i in state.trace.methods.sections if i.title == "Pumps"]
    [item] = [i for i in section.items if "first crossing" in i]
    assert (
        "or, with no such pump, converged closed with the head across it within the closed tie's "
        "band about its shutoff head, |EGL_d − EGL_s − s² H₀(0)| ≤ max(8 ulp of s² H₀(0), "
        "1e-09 m), a band that holds the round-off of the inputs and of the linear solve, and "
        "genuine offsets below 1e-09 m too, the only such pump, and re-opened (whether its rule "
        "re-opened it may "
        "have been decided by that round-off), its rule then re-opening it within the band for "
        "the rest of the solve"
    ) in item
    assert "(this solve: PU (closed at the tie))" in item
    assert "first running point" not in item


SEARCHED_FOR = (
    "It was searched for the first crossing at the scanned flows of its own head balance (the "
    "curve's points and four equal parts of each rising piece), m(Q) = s² H₀(Q/s) − "
    "(EGL_d − EGL_s) with the network solved at each fixed flow Q as for its system curve: none "
    "was found, "
)
"""The opening of the trace note on a search that found no crossing."""


def pumps_section(state: Any) -> Any:
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    return section


def test_the_trace_and_the_methods_say_where_a_search_found_no_crossing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: every solve's methods summary explains its iterations. A search that finds
    no crossing spends its solves at fixed flows, which the counts include, and leaves the pump
    where 1.6.6's loop takes it: the pump's trace says it was searched, why none was found, with
    the flow it ended at, its solves and their Newton iterations, and that its state is 1.6.6's;
    the methods summary has a Pumps item naming it, citing D9, worded to the scan. The 1.6.6
    review's ser_tiny_rise_drooping_s1.0_off0.01 (R2 0.01 m above both pumps' 30 m shutoff
    heads): with either kernels the solve converges with PB closed and PA open at zero flow behind
    it, dead-headed, and PA is searched (the second trigger); the search's first solve at a fixed
    flow, the first scanned flow s × 0.01 / 4, has no head across PA, its forced flow's way out
    closed. The answer's statuses and flows are 1.6.6's."""
    project = series(TINY_RISE, DROOPING, H_R1 + 60.0 + 0.01)
    plain = outer_loop(project, search=False)
    assert plain.converged, plain.message
    watch = Searches(monkeypatch)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    [(pump_id, _, (miss, spent))] = watch.calls
    assert pump_id == "PA"
    assert not isinstance(miss, solver_status.FirstRunningPoint)  # the premise: none found
    assert spent > 0
    assert state.pump_results["PA"].operating_flow == 0.0  # the premise: PA at zero flow
    assert state.pump_results["PB"].status == "no_flow"
    first = scanned_flows(TINY_RISE)[0]
    assert first == 0.01 / PARTS

    # The note opens with why PA was searched (the second trigger; the review of slice A,
    # TRACEABILITY-3): it converged open at zero flow, dead-headed behind PB.
    trigger = outer_loop(project).triggers["PA"]
    assert trigger.kind == "zero_flow"
    [note] = [n for n in state.trace.elements["PA"].notes if SEARCHED_FOR in n]
    assert note == (
        f"{zero_flow_words(trigger.flow)}{SEARCHED_FOR}the solve at Q = {first:.10g} m³/s gave no "
        "head across it (it did not "
        "converge, the pump's link was starved, or its sides lay on different free levels), in "
        f"1 solve(s) at fixed flows ({spent} Newton iterations, counted in the solve's). Its "
        "state is the one the solve reached without the search, as on 1.6.6 (method 1.6.7; "
        "status._first_running_point)."
    )
    section = pumps_section(state)
    [item] = [i for i in section.items if "found none" in i]
    assert item.startswith(
        "A search for the first crossing at the scanned flows (the curve's points and four equal "
        "parts of each rising piece) of a fixed-speed pump's own head balance"
    )
    assert "as for its system curve" in item
    assert f"at each of its {solver_status.SEARCH_HALVINGS} halvings toward zero flow" in item
    assert "or a solve at a fixed flow with no head across the pump" in item
    # The third trigger in the same words as the first-crossing item and the trace: within the
    # closed tie's band, which also holds genuine offsets below 1e-9 m, not "within round-off"
    # (the review of slice A, ADVERSARIAL-4).
    assert (
        "with which the solve would end open at zero flow or closed with the head across it "
        "within the closed tie's band about its shutoff head, found none"
    ) in item
    assert "within round-off" not in item
    assert "The pump is then where the solve takes it without the search, as on 1.6.6" in item
    assert item.endswith(
        "the Newton iterations of the search's solves at fixed flows are counted (this solve: "
        f"PA (open at zero flow): no head at Q = {first:.6g} m³/s, 1 solve(s) at fixed flows, "
        f"{spent} Newton iterations)."
    )
    assert "first running point" not in item
    assert not any("had its open state solved from the first crossing" in i for i in section.items)
    assert sum("decision D9" in r for r in section.references) == 1

    outcome = outer_loop(project)
    assert np.array_equal(outcome.gga.flows, plain.gga.flows)
    assert {c: k.status for c, k in outcome.controls.items()} == {
        c: k.status for c, k in plain.controls.items()
    }
    assert not outcome.searches
    [(missed, record)] = outcome.missed.items()
    assert missed == "PA"
    assert (record.reason, record.flow, record.solves, record.iterations) == (
        "no_head",
        first,
        1,
        spent,
    )
    assert outcome.inner_iterations == plain.inner_iterations + spent


def top_level_runs(
    monkeypatch: pytest.MonkeyPatch, watch: Searches
) -> list[solver_status.OuterLoopResult]:
    """Records the runs of ``run_outer_loop``'s chain (not a search's own forced solves)."""
    real = solver_status._outer_loop
    runs: list[solver_status.OuterLoopResult] = []

    def watched(built: Any, **kwargs: Any) -> solver_status.OuterLoopResult:
        outcome = real(built, **kwargs)
        if not watch.depth:
            runs.append(outcome)
        return outcome

    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    return runs


PEAK_FLOW = 0.8 * 0.01
"""m³/s: the two-maxima curve's highest point's flow at speed 0.8, s Q₀,peak (its first point at
31 m, 0.01 m³/s, by the affinity laws)."""


def test_the_trace_and_the_methods_say_where_a_run_from_a_crossing_was_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10: where the run from a crossing does not converge, the chain runs 1.6.6's loop
    and its answer stands (``run_outer_loop``), both runs' iterations counted. The pump's trace
    says where its open state started, that the run did not converge and why, and what that run
    spent; the methods summary has an item saying so; and 1.6.6's own step in the run that
    stands, the retried pump solved once more from its curve's highest point's flow
    (``_forward_flow``), is named in both too. The two-maxima line at speed 0.8 (L1 50 m, L2
    100 m) at the tie, its crossing's flows given a reverse flow through PU, as in
    ``test_a_search_run_that_does_not_converge_leaves_the_1_6_6_answer``."""
    project = SEARCHED["retry_two_maxima_s0.8"]()

    def reverse(built: Any, pump_id: str, **kwargs: Any) -> Any:
        found, spent = watch.real_search(built, pump_id, **kwargs)
        assert found is not None
        flows = found.flows.copy()
        flows[built.pumps[pump_id].link_index] = -0.05
        return solver_status.FirstRunningPoint(
            found.flow, flows, found.bracket, found.solves
        ), spent

    watch = Searches(monkeypatch, reverse)
    runs = top_level_runs(monkeypatch, watch)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    [(_, _, (found, _))] = watch.calls
    replaced, kept = runs  # the premise: the run from the crossing was replaced
    assert not replaced.converged
    assert replaced.searches == {"PU": found}
    low, high = found.bracket
    spent = f"{replaced.inner_iterations} Newton iterations in {replaced.outer_iterations} outer "

    notes = state.trace.elements["PU"].notes
    [note] = [n for n in notes if "but that run did not converge" in n and "first crossing" in n]
    # ... opening with why it was searched, its retry (the review of slice A, TRACEABILITY-3)
    assert note == (
        f"{RETRIED}Its open state was solved from the first crossing at the scanned flows of its "
        "own head "
        f"balance, Q = {found.flow:.10g} m³/s (between Q = {low:.10g} m³/s and Q = {high:.10g} "
        f"m³/s, in {found.solves} solves at fixed flows), but that run did not converge "
        f"({replaced.message}); the network was solved again without the search, as on 1.6.6, "
        f"and that answer stands ({spent}iteration(s) in the run replaced, counted in the "
        "solve's) (method 1.6.7; status.run_outer_loop)."
    )
    [forward] = [n for n in notes if "highest point's flow" in n]
    assert forward == (
        "Its retry, its open state solved again from zero flow through it, left it open at zero "
        "flow, so its open state was solved once more from its curve's highest point's flow, "
        f"s Q₀,peak = {PEAK_FLOW:.10g} m³/s, no search for the first crossing at the scanned flows "
        "having started it (method 1.6.6; status._forward_flow)."
    )
    section = pumps_section(state)
    [item] = [i for i in section.items if i.startswith("The solve from the first crossing")]
    assert item == (
        f"The solve from the first crossing at the scanned flows (PU at Q = {found.flow:.6g} "
        "m³/s) did not converge, so the network was solved again without the search, as on "
        "1.6.6, and that answer stands; the Newton iterations of both runs are counted "
        f"({spent}iteration(s) in the run replaced: {replaced.message})."
    )
    [stepped] = [i for i in section.items if "s Q₀,peak (method 1.6.6)" in i]
    assert stepped.startswith(
        "A fixed-speed pump on a curve that rises at zero flow, retried (its rule closed it on "
        "reverse flow alone in a cycle, and re-opened it) and left open at zero flow by its open "
        "state's solve from zero flow through it"
    )
    assert "no search for the first crossing at the scanned flows having started it" in stepped
    assert stepped.endswith("(this solve: PU).")
    assert not any("had its open state solved from the first crossing" in i for i in section.items)
    assert "first running point" not in note + item + stepped
    assert kept.forwarded == ("PU",)  # 1.6.6's forward step, in the run that stands


def test_the_trace_and_the_methods_say_where_a_run_from_the_highest_point_was_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D10, 1.6.6's step (``run_outer_loop``, step 3): where the run with a retried pump
    solved once more from its curve's highest point's flow does not converge, the loop runs
    without that step, as on 1.6.5, and its answer stands. The pump's trace and the methods
    summary say so, with what that run spent. The two-maxima line at speed 0.8 as above, its
    search finding nothing (patched) and its forward start made a reverse flow (patched, as in
    ``test_pump_above_shutoff.test_a_forward_solve_that_does_not_converge_leaves_the_1_6_5_answer``;
    the words give the step's own flow, s Q₀,peak)."""
    project = SEARCHED["retry_two_maxima_s0.8"]()
    watch = Searches(monkeypatch, nothing_found)
    monkeypatch.setattr(solver_status, "_forward_flow", lambda built, pump_id: -0.05)
    runs = top_level_runs(monkeypatch, watch)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    replaced, kept = runs  # the premise: the run with the forward step was replaced
    assert not replaced.converged
    spent = f"{replaced.inner_iterations} Newton iterations in {replaced.outer_iterations} outer "

    [note] = [n for n in state.trace.elements["PU"].notes if "highest point's flow" in n]
    assert note == (
        "Its retry, its open state solved again from zero flow through it, left it open at zero "
        "flow, so its open state was solved once more from its curve's highest point's flow, "
        f"s Q₀,peak = {PEAK_FLOW:.10g} m³/s, no search for the first crossing at the scanned flows "
        f"having started it, but that run did not converge ({replaced.message}); the network was "
        f"solved again without that step, as on 1.6.5, and that answer stands ({spent}"
        "iteration(s) in the run replaced, counted in the solve's) (method 1.6.6; "
        "status.run_outer_loop)."
    )
    section = pumps_section(state)
    [item] = [i for i in section.items if "without that step" in i]
    assert item == (
        "The solve with a retried pump solved once more from its curve's highest point's flow, "
        "s Q₀,peak (method 1.6.6; PU), no search for the first crossing at the scanned flows "
        "having started it, did not converge, so the network was solved again without that step, "
        "as on 1.6.5, and that answer stands; the Newton iterations of every run are counted "
        f"({spent}iteration(s) in the run replaced: {replaced.message})."
    )
    assert not any("s Q₀,peak (method 1.6.6)" in i for i in section.items)  # none in the answer
    assert (replaced.forwarded, kept.forwarded) == (("PU",), ())


# --------------------------------------------------------------------------- the search's cost


def test_the_halvings_toward_zero_flow_start_from_the_solve_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of slice A (ADVERSARIAL-1): where the first scanned flow already has m ≤ 0, the
    search halves it toward zero flow, at most SEARCH_HALVINGS times. Each halving's solve at a
    fixed flow starts from the solve before it, at twice its flow, as Brent's evaluations start
    from the bracket's low end (``status._warm_start``); only the first scanned flow is solved
    from the network's initial state. HALVE at the tie on 100 m + 200 m pipes: zero flow is the
    balance the pump keeps (its PCHIP slope at Q = 0, 7.5 m per m³/s, is below the line's laminar
    slope, 12.49 m per m³/s, both written out at HALVE), so the pump converges open at zero flow,
    is searched (the second trigger), and every halving has m ≤ 0: the search finds no crossing
    after 13 solves, and the answer is 1.6.6's."""
    flows, heads = zip(*HALVE, strict=True)
    slope = float(PchipInterpolator(flows, heads).derivative()(0.0))
    assert slope == pytest.approx(3.0 * (30.1 - 30.0) / 0.04, rel=1e-9)
    # Hagen–Poiseuille, Darcy–Weisbach with f = 64/Re: h = 128 μ L Q / (π ρ g D⁴)
    laminar = 128.0 * MU * (100.0 + 200.0) / (math.pi * RHO * fluids_constants.g * D**4)
    assert slope < laminar  # the premise: zero flow is the balance the pump keeps
    project = network(HALVE, TIE, 100.0, 200.0)
    plain = outer_loop(project, search=False)
    watch = Searches(monkeypatch)
    outcome = outer_loop(project)
    [(pump_id, _, (miss, spent))] = watch.calls
    assert pump_id == "PU"
    assert isinstance(miss, solver_status.SearchMiss)
    assert (miss.reason, miss.solves, miss.iterations) == ("halvings", 13, spent)
    first = scanned_flows(HALVE)[0]
    halved = [first / 2.0**k for k in range(solver_status.SEARCH_HALVINGS + 1)]
    assert [solve["forced_flows"]["PU"] for solve in watch.forced_solves] == halved
    assert watch.forced_solves[0]["warm"] is None
    assert all(solve["warm"] is not None for solve in watch.forced_solves[1:])
    assert np.array_equal(outcome.gga.flows, plain.gga.flows)
    assert outcome.controls["PU"].status is plain.controls["PU"].status


def test_a_search_that_finds_no_crossing_near_zero_flow_costs_about_one_solve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of slice A (ADVERSARIAL-1): HALVE at the tie on 100 m + 200 m pipes beside a
    separate ladder of 40 Crane-tee pairs. As first built, the search's 13 solves at fixed flows
    each started from the network's initial state and each cost about a whole solve: 9,295 Newton
    iterations against the 742 of the solve without the search, and beside 100 rungs the request
    ran out of its 45 s budget. Started from the solve before, the 12 halvings cost a few
    iterations each, and the search costs about the first scanned flow's solve, about one solve
    of the network: here less than twice the solve without the search."""
    project = network(HALVE, TIE, 100.0, 200.0, rungs=40)
    plain = outer_loop(project, search=False)
    assert plain.converged, plain.message
    watch = Searches(monkeypatch)
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    [(_, _, (miss, spent))] = watch.calls
    assert isinstance(miss, solver_status.SearchMiss)
    assert (miss.reason, miss.solves) == ("halvings", 13)
    assert np.array_equal(outcome.gga.flows, plain.gga.flows)
    assert outcome.inner_iterations == plain.inner_iterations + spent
    assert spent < 2 * plain.inner_iterations, (spent, plain.inner_iterations)


def lines(*each: tuple[Sequence[tuple[float, float]], float, float, float]) -> Project:
    """Separate pump lines, one per (curve, R2, L1, L2) of ``each``, each ``network``'s line:
    R1 (2 m) → L1 → PU → L2 → R2, then R1_1 → PU_1 → R2_1 and so on."""

    def pipe(cid: str, a: str, b: str, length: float) -> Any:
        return connect(cid, a, b, [custom_pipe(D, length, ROUGHNESS)])

    components: list[Any] = []
    connections: list[Any] = []
    for k, (_, h2, l1, l2) in enumerate(each):
        s = "" if k == 0 else f"_{k}"
        components += [
            reservoir(f"R1{s}", 0.0, H_R1, nominal_size=D),
            pump_component(f"PU{s}", 0.0, f"C{k}", nominal_size=D),
            reservoir(f"R2{s}", 0.0, h2, nominal_size=D),
        ]
        connections += [
            pipe(f"L1{s}", f"R1{s}:port_1", f"PU{s}:suction", l1),
            pipe(f"L2{s}", f"PU{s}:discharge", f"R2{s}:port_1", l2),
        ]
    return make_project(
        "lines",
        "Separate pump lines (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[pump_curve(f"C{k}", points) for k, (points, *_) in enumerate(each)],
    )


BESIDE_HALVE = (DROOPING, H_R1 + 28.0, 2.0, 2.0), (HALVE, TIE, 100.0, 200.0)
"""PU on the drooping curve running within its shutoff head, beside a separate line PU_1 on HALVE
at the tie on 100 m + 200 m pipes, which converges open at zero flow, the balance it keeps
(``test_the_halvings_toward_zero_flow_start_from_the_solve_before``)."""


def beside_halve(project: Project) -> Project:
    """``project`` beside BESIDE_HALVE's separate HALVE line at the tie (R1_1 → PU_1 → R2_1, its
    curve the library's last), which a solve's or a curve point's solve searches at zero flow."""
    other = lines(*BESIDE_HALVE)
    return project.model_copy(
        update={
            "components": [
                *project.components,
                *(c for c in other.components if c.id.endswith("_1")),
            ],
            "connections": [
                *project.connections,
                *(c for c in other.connections if c.id.endswith("_1")),
            ],
            "pump_library": [*project.pump_library, other.pump_library[1]],
        }
    )


def test_a_curves_searches_stop_at_its_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of slice A (ADVERSARIAL-2): every point of a system curve is a solve with the
    pump's flow fixed, in which another pump left open at zero flow is searched as in a solve.
    BESIDE_HALVE: at each point of PU's curve PU_1 converges open at zero flow and is searched
    (the second trigger), its 13 solves finding no crossing; as first built every one of the 41
    points ran that search (the review's two tie lines on a 50-point curve rising to its end,
    each search 196 solves, beside a 40-rung Crane ladder, lost 24 of their 41 points to the 45 s
    budget). The searches of one curve's points now run
    together at most about as many solves at fixed flows as the curve has points
    (``status.search_allowance``): no search starts once they have, the later points are solved
    without it, as on 1.6.6, and every point is the same as with no search finding a crossing."""
    from opensolve_pipe.services.solver import system_curve

    project = lines(*BESIDE_HALVE)
    watch = Searches(monkeypatch)
    curve = system_curve(project, "PU", num_points=41)
    assert all(point.head is not None for point in curve.points)
    outcomes = [out for _, _, (out, _) in watch.calls]
    assert {pump_id for pump_id, _, _ in watch.calls} == {"PU_1"}  # the premise
    assert all(isinstance(o, solver_status.SearchMiss) for o in outcomes)
    assert all(o.reason == "halvings" and o.solves == 13 for o in outcomes)
    solves = [o.solves for o in outcomes]
    assert sum(solves[:-1]) < len(curve.points), solves  # none starts once they have run 41

    monkeypatch.undo()
    Searches(monkeypatch, lambda *a, **k: (solver_status.SearchMiss("no_crossing", 0.0, 0, 0), 0))
    none = system_curve(project, "PU", num_points=41)  # every search finding nothing at once
    assert [(p.flow, p.head) for p in curve.points] == [(p.flow, p.head) for p in none.points]


def test_the_solves_trace_says_where_a_curves_searches_stopped() -> None:
    """CLAUDE.md D10: /solve's own system curves (``SolveOptions.include_system_curve``) take the
    same allowance, and the pump's trace note on its system curve says how many of its points'
    solves took no search, and why. BESIDE_HALVE: the points of PU's curve search PU_1 until the
    curve's allowance is spent."""
    from opensolve_pipe.models.api import SolveOptions

    state = solve_project(lines(*BESIDE_HALVE), SolveOptions())
    assert state.converged, state.convergence.message
    [note] = [n for n in state.trace.elements["PU"].notes if n.startswith("System curve:")]
    assert len(state.pump_results["PU"].system_curve or []) == 41
    found = re.search(
        r"; the search for a first crossing \(method 1\.6\.7\) was left out of (\d+) of its "
        r"points' solves, the searches of the points before having run (\d+) solves at fixed "
        r"flows, at least the curve's allowance of 41, one per point \(status\.search_allowance\)",
        note,
    )
    assert found is not None, note
    assert int(found.group(1)) > 0
    assert int(found.group(2)) >= 41


def test_two_tie_lines_left_open_at_zero_flow_are_not_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of slice A (ADVERSARIAL-3) pins a limit of the triggers: the second asks for
    exactly one open pump at zero flow, the first for exactly one pump retried. Two identical
    two-maxima tie lines on 2 m + 2 m pipes: with the default kernels both pumps are retried at
    once and the statuses oscillate; with Haswell's both converge open at zero flow (measured);
    with either no search runs, and the answer is 1.6.6's, kernel split and all."""
    project = lines((TWO_MAXIMA, TIE, 2.0, 2.0), (TWO_MAXIMA, TIE, 2.0, 2.0))
    plain = outer_loop(project, search=False)
    watch = Searches(monkeypatch)
    outcome = outer_loop(project)
    assert not watch.calls
    assert not outcome.searches
    assert not outcome.missed
    same_answer(outcome, plain)


def test_the_iteration_counts_say_what_they_count() -> None:
    """The review of slice A (TRACEABILITY-8): the API's own descriptions of the counts, the
    source of the generated OpenAPI and frontend types, say what each counts since 1.6.7: Newton
    iterations of every inner solve, a search's solves at fixed flows included, and outer
    iterations of every run of the outer loop, to which those solves add none
    (``test_the_counts_include_every_forced_solve``)."""
    from opensolve_pipe.models.results import ConvergenceReport

    fields = ConvergenceReport.model_fields
    # ... and, since slice C's run again with bridge steps (merged with slice A), that a run again
    # the request's time budget cut short is not counted: its answer is the first run's, with the
    # first run's counts (``status._bridge_rerun``'s 'out_of_time';
    # test_bridge_steps.test_a_rerun_stopped_by_the_deadline_leaves_the_first_runs_answer).
    assert fields["inner_iterations"].description == (
        "Newton iterations of every inner solve: every run of the outer loop, a held pump's closed "
        "trials and every solve at a fixed flow of a search for a first crossing (method 1.6.7); "
        "not those of a run again with bridge steps that the request's time budget cut short, "
        "whose answer is the first run's (method 1.6.7)"
    )
    assert fields["outer_iterations"].description == (
        "Status / tee-K iterations of every run of the outer loop (a search's solves at fixed "
        "flows add none; a run again with bridge steps that the request's time budget cut short "
        "adds none)"
    )


def test_a_station_pump_reopened_at_the_closed_tie_and_closed_again_says_why() -> None:
    """The review of slice A (TRACEABILITY-10): par_crane_rising_drooping_s0.8_off0 (PA on the
    rising curve, PB on the drooping one, between Crane tees, at speed 0.8 and the tie). PB
    converges closed with the head across it 3.6e-15 m above its shutoff head, is re-opened at
    the closed tie and solved from its first crossing. As first built, its rule closed it again
    within the band and, a pump being re-opened at the tie once in a run, it ended at no flow, its
    note saying the linear solve's last bits had decided a tie that its final state then ignored.
    With the tie's decision kept for the rest of the run, the run from the crossing does not
    converge, and 1.6.6's run without the search stands (``status.run_outer_loop``); PB's note
    says so, opening with its closed tie. Which state the station reports is the owner's
    question (proposal §8 A-3); its words are this slice's."""
    s = 0.8
    state = solve_project(
        parallel(SHAPES["rising"], DROOPING, H_R1 + s * s * 30.0, speed=s, tee="crane")
    )
    assert state.converged, state.convergence.message
    assert state.pump_results["PB"].status == "no_flow"
    notes = state.trace.elements["PB"].notes
    assert not any("was decided by the linear solve's last bits" in n for n in notes)
    assert not any(n.startswith("Closed at the tie:") for n in notes)  # no search in the answer
    [note] = [n for n in notes if "but that run did not converge" in n]
    assert note.startswith(
        "Closed at the tie, the head across it closed within the closed tie's band of its shutoff "
        "head, it was re-opened (method 1.6.7; status._closed_at_tie). Its open state was solved "
        "from the first crossing at the scanned flows"
    )
    assert "the network was solved again without the search, as on 1.6.6, and that answer" in note


def test_the_words_say_what_kept_a_pump_reopened_at_the_closed_tie_closed() -> None:
    """The review of slice A (TRACEABILITY-10): where a pump re-opened at the closed tie ends not
    running in the same run, its note gives the head across it there against the band: outside
    it, its rule keeps it closed (CS-2); within it, its rule, which re-opens it there, was not
    what was applied (a side beside a closed-off or disconnected section)."""
    from opensolve_pipe.services.solver.trace import _closed_again

    assert _closed_again(30.0 + 2.0e-9, 30.0) == (
        f" There |EGL_d − EGL_s − s² H₀(0)| = {2.0e-9 + 30.0 - 30.0:.10g} m, outside the closed "
        "tie's band (1e-09 m), where its rule keeps it closed (CS-2)."
    )
    assert _closed_again(30.0 + 28.0 * math.ulp(30.0), 30.0).endswith(
        "within the closed tie's band (1e-09 m), but its rule was not applied there: a side of it "
        "lies in, or beside, a section closed off or disconnected from every fixed head "
        "(status._update_controls)."
    )


def test_a_pump_groups_curve_says_where_its_searches_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of slice A (ADVERSARIAL-2), CLAUDE.md D10: a pump group's curves take the same
    allowance, and the group's methods section says how many of its points' solves took no
    search, and why. Two drooping pumps in parallel (ideal tees, R2 28 m above R1) beside a
    separate HALVE line at the tie: each point of the group system curve is a solve in which
    PU_1 converges open at zero flow and is searched, 13 solves each finding nothing. The case's
    solve and the duty's point, which a pump's own curve does not solve, search outside the
    curve's allowance, as a solve does, and the group curve that sets its default flowMax (the
    station solved alone, PU_1 held closed) searches nothing; its rises have an allowance of
    their own (the cross-slice review of the solver limits, CR-1: as built through b5aa17d one
    allowance held them all, the duty's point's search included)."""
    from opensolve_pipe.services.pump_groups import group_system_curve

    project = beside_halve(parallel(DROOPING, DROOPING, H_R1 + 28.0))
    real = solver_status._first_running_point
    inside: list[solver_status.SearchAllowance | None] = []

    def search(*args: Any, **kwargs: Any) -> Any:
        inside.append(solver_status._allowance.get())  # a curve's point's, or none
        return real(*args, **kwargs)

    watch = Searches(monkeypatch, search)
    curve = group_system_curve(project, ["PA", "PB"], num_points=41)
    assert {pump_id for pump_id, _, _ in watch.calls} == {"PU_1"}  # the premise
    assert inside[:2] == [None, None]  # the case's own solve and the duty's point
    assert len({id(a) for a in inside if a is not None}) == 1  # the grid's (and limit points')
    solves = [
        out.solves
        for (_, _, (out, _)), point in zip(watch.calls, inside, strict=True)
        if point is not None
    ]
    assert len(solves) > 1  # the premise: the points search PU_1
    assert sum(solves[:-1]) < 41, solves
    [item] = [i for i in curve.methods.items if "search for a first crossing" in i]
    assert re.fullmatch(
        r"The search for a first crossing \(method 1\.6\.7\) was left out of \d+ of the curve's "
        r"points' solves, the searches of the points before having run \d+ solves at fixed "
        r"flows, at least the curve's allowance of 41, one per point "
        r"\(status\.search_allowance\)\.",
        item,
    ), item


@pytest.mark.parametrize("given", [True, False], ids=["flowMax given", "flowMax by default"])
@pytest.mark.parametrize(("shape", "points"), [("two_maxima", 7), ("hump", 13)])
def test_a_station_of_one_pump_gives_its_pump_s_curve_where_its_duty_s_point_searches(
    shape: str, points: int, given: bool
) -> None:
    """CLAUDE.md D21: a station of one pump gives its pump's /system-curve bit for bit at every
    flow of the grid but the duty's own. Slice A's parallel family (PA on the two-maxima curve or
    the hump, PB on RL_48, ideal tees, speed 0.9, R2 at the tie, 2 + 0.81 × 30 = 26.3 m) beside
    the separate HALVE tie line, which a curve point's solve searches at zero flow (13 solves at
    fixed flows, a miss). The group system curve solves its duty's point, warm from the case's
    solve, before its grid, and, with flowMax by default, the group curve's rises that set it
    first; the pump's own curve solves neither. As built through b5aa17d all of them ran inside
    the grid's search allowance (``status.search_allowance``), so the duty's point's search spent
    it and the grid's point at no flow took no search: PB's statuses oscillated there, where the
    pump's own curve searches PB and converges (the cross-slice review of the solver limits,
    CR-1: ``pump_group_check``'s (t3) with either OpenBLAS kernel, flowMax given). The duty's
    point and its first start are now solved outside any allowance, as the case's solve is, and
    the rises in one of their own, so that the grid's allowance starts where the pump's own
    curve's does."""
    from opensolve_pipe.services.pump_groups import group_system_curve
    from opensolve_pipe.services.solver.system_curve import system_curve
    from tests.differential.pump_group_check import one_member_problems

    speed = 0.9
    curve = HUMP if shape == "hump" else SHAPES[shape]
    project = beside_halve(parallel(curve, RL_48, H_R1 + speed * speed * 30.0, speed=speed))
    top = 0.04 * speed if given else None
    group = group_system_curve(project, ["PA"], flow_min=0.0, flow_max=top, num_points=points)
    assert group.flow_range is not None
    flows = {"flow_min": 0.0, "flow_max": group.flow_range.max, "num_points": points}
    own = system_curve(project, "PA", **flows)
    assert own.points[0].head is not None  # the premise: the pump's own curve converges at 0
    assert one_member_problems("PA", group, own).problems == []


def test_a_station_of_one_pump_gives_its_pump_s_curve_whatever_its_rises_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.md D21 at the default flowMax: the group curve's rises that set it are solves the
    pump's own /system-curve does not make, and their searches for a first crossing have an
    allowance of their own (``status.search_allowance``), so that however much they spend the
    grid's allowance starts where the pump's own curve's does (the cross-slice review of the
    solver limits, CR-1). Slice A's two-maxima family as above, its rises taken to have spent
    their allowance (as a station whose members are searched at their rises would): the grid's
    point at no flow still searches PB and converges, as in the pump's own curve, and the
    methods say where the rises' allowance left a search out. As built through b5aa17d the rises
    shared the grid's allowance, and that point took no search; so it does on a scratch tree with
    only the rises put back in the grid's allowance, with either OpenBLAS kernel. (Beside the
    HALVE line: without it the pump's own curve does not converge at no flow with the Haswell
    kernels, so the premise would hold on one kernel only.)"""
    from opensolve_pipe.services import pump_groups
    from opensolve_pipe.services.solver.system_curve import system_curve
    from tests.differential.pump_group_check import one_member_problems

    real = pump_groups._default_flow_max

    def spent_first(*args: Any, **kwargs: Any) -> Any:
        allowance = solver_status._allowance.get()
        assert allowance is not None  # the rises' searches are bounded
        allowance.spent = allowance.solves  # as if the rises' searches had spent it
        return real(*args, **kwargs)

    monkeypatch.setattr(pump_groups, "_default_flow_max", spent_first)
    speed = 0.9
    project = beside_halve(parallel(TWO_MAXIMA, RL_48, H_R1 + speed * speed * 30.0, speed=speed))
    group = pump_groups.group_system_curve(project, ["PA"], num_points=7)
    assert group.flow_range is not None
    flows = {"flow_min": 0.0, "flow_max": group.flow_range.max, "num_points": 7}
    own = system_curve(project, "PA", **flows)
    assert own.points[0].head is not None  # the premise: the pump's own curve converges at 0
    assert one_member_problems("PA", group, own).problems == []
    [item] = [i for i in group.methods.items if i.startswith("Setting the default flowMax")]
    assert re.fullmatch(
        r"Setting the default flowMax, the search for a first crossing \(method 1\.6\.7\) was left "
        r"out of [1-9]\d* of the group curve's rises' solves, the searches of the points before "
        r"having run 7 solves at fixed flows, at least the curve's allowance of 7, one per point "
        r"\(status\.search_allowance\)\.",
        item,
    ), item
