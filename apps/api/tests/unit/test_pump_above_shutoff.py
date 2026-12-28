"""A fixed-speed pump on a curve that rises above its shutoff head (loose ends C, item 2; CLAUDE.md
D9, a deliberate departure from EPANET 2.2; ``status._no_fixed_point``, ``_closed_state_holds``).

EPANET 2.2's pumpstatus closes a running pump whose head exceeds its shutoff head s²H₀(0) + Htol
and re-opens a closed one once the head across it is within s²H₀(0) (``status.pump_status``).
EPANET accepts only head curves that fall with flow, where no running point lies above the
shutoff head. On a curve that rises above it, with the static head just below it, the running
point does: open, the rule closes the pump; closed, with the static head across it, the rule
re-opens it. 1.6.4 ended "statuses oscillate". The one state of the two that holds is running:
the pump is held open, its head test against its curve's highest point, while closed it would
re-open. With the static head above the shutoff head (loose ends CS-2's band) the closed state
holds and the pump stays at no flow, as the owner decided (B2).

The line is the reference suite's ``derivations_messages_a2.PumpLine``: R1 (2 m) → L1, 10 m of
0.1 m pipe → PU → L2, 20 m of 0.1 m pipe → R2, roughness 4.5·10⁻⁵ m, 998 kg/m³ and 1 mPa·s (test
inputs). Its running point is the root of H(Q) = (h2 − 2 m) + h_L1(Q) + h_L2(Q), written out here
from the cited functions (CLAUDE.md D8): H(Q) SciPy's PchipInterpolator through the curve's
points (Fritsch–Carlson; design §2.2), h_L = f (L/D) v²/(2g) with f from fluids.friction.Colebrook
and g fluids.constants.g, solved by brentq; no expected number comes from solver code.
"""

import json
import math
import os
import platform
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fluids.constants import g
from fluids.friction import Colebrook, friction_laminar
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.components import Pump
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.builder import build_network
from tests.reference import network_check as nc
from tests.reference.case_format import custom_fluid, make_project, pump_curve, reservoir
from tests.reference.case_format import pump as pump_component
from tests.reference.derivations_messages_a2 import (
    DROOPING,
    FLUID_NAME,
    H_R1,
    MU,
    NU,
    RHO,
    PumpLine,
)
from tests.reference.line import ROUGHNESS, Line

from .helpers import beside_plugged_gate

D = 0.1
"""m: the bore of both pipes of the line (``PumpLine``)."""
L1, L2 = 10.0, 20.0
"""m: the suction and discharge pipes (``PumpLine`` defaults)."""
HTOL = 1.0e-4
"""m: the status head tolerance (design §5, EPANET's Htol)."""
Q_LOW = 0.002
"""m³/s: the low end of the root search, turbulent in both pipes (Re ≈ 2.5·10⁴, asserted)."""

F4 = (0.0, 0.01, 0.02, 0.03)
F5 = (0.0, 0.01, 0.02, 0.03, 0.04)
SHAPES: dict[str, tuple[tuple[float, float], ...]] = {
    "drooping": DROOPING,
    "flat_top": tuple(zip(F4, (30.0, 31.0, 31.0, 20.0), strict=True)),
    "rise_level": tuple(zip(F4, (30.0, 31.0, 31.0, 31.0), strict=True)),
    "rising": tuple(zip(F4, (30.0, 31.0, 32.0, 33.0), strict=True)),
    "droop_then_rise": tuple(zip(F4, (30.0, 31.0, 28.0, 33.0), strict=True)),
    "two_maxima": tuple(zip(F5, (30.0, 31.0, 29.0, 31.0, 20.0), strict=True)),
}
"""Curves (m³/s, m) that rise above their 30 m shutoff head to a highest point of 31 to 33 m
(test inputs)."""
OSCILLATE = "statuses oscillate between states already solved (components: PU)"


def pipe_loss(q: float, length: float) -> float:
    """Darcy–Weisbach head loss of one line pipe, m (turbulent; asserted)."""
    area = math.pi * D * D / 4.0
    v = q / area
    reynolds = v * D / NU
    assert reynolds >= 4000.0, reynolds
    return float(Colebrook(reynolds, ROUGHNESS / D)) * length / D * v * v / (2.0 * g)


def mismatch(
    points: Sequence[tuple[float, float]], h2: float, lengths: tuple[float, float] = (L1, L2)
) -> Callable[[float], float]:
    """Q -> pump head minus system head, m, on the curve's points (PCHIP)."""
    flows, heads = zip(*points, strict=True)
    curve = PchipInterpolator(flows, heads)

    def f(q: float) -> float:
        return float(curve(q)) - (h2 - H_R1 + sum(pipe_loss(q, length) for length in lengths))

    return f


def running_points(
    points: Sequence[tuple[float, float]], h2: float, lengths: tuple[float, float] = (L1, L2)
) -> list[float]:
    """Every root of ``mismatch`` on [Q_LOW, the last point's flow], refined by brentq."""
    f = mismatch(points, h2, lengths)
    grid = np.linspace(Q_LOW, points[-1][0], 3001)
    roots: list[float] = []
    for a, b in pairwise(float(q) for q in grid):
        if f(a) == 0.0:
            roots.append(a)
        elif f(a) * f(b) < 0.0:
            roots.append(float(brentq(f, a, b, xtol=1.0e-15)))
    return roots


def pump_head(points: Sequence[tuple[float, float]], q: float) -> float:
    flows, heads = zip(*points, strict=True)
    return float(PchipInterpolator(flows, heads)(q))


def solve_line(
    points: Sequence[tuple[float, float]], h2: float, max_iterations: int = 100
) -> SolvedState:
    project = PumpLine(tuple(points), h2).project()
    options = project.settings.solver_options.model_copy(update={"max_iterations": max_iterations})
    settings = project.settings.model_copy(update={"solver_options": options})
    return solve_project(project.model_copy(update={"settings": settings}))


def notes(state: SolvedState, element: str = "PU") -> list[str]:
    return state.trace.elements[element].notes


def pumps_section(state: SolvedState) -> tuple[list[str], list[str]]:
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    return section.items, section.references


@pytest.mark.parametrize("max_iterations", [100, 1000])
@pytest.mark.parametrize("h2", [31.5, 31.0])
def test_a_drooping_curve_just_below_its_shutoff_head_runs(h2: float, max_iterations: int) -> None:
    """Static heads 29.5 and 29.0 m against the drooping curve's 30 m shutoff head: one running
    point, above the shutoff head and within the curve's 31 m peak, at both Maximum iterations
    (Newton converges in a few iterations; the limit plays no part)."""
    [q] = running_points(DROOPING, h2)
    head = pump_head(DROOPING, q)
    assert 30.0 + HTOL < head <= 31.0  # EPANET's head test would close it; within the peak
    state = solve_line(DROOPING, h2, max_iterations)
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert pump.status == "running"
    assert pump.operating_flow == pytest.approx(q, rel=1e-9)
    assert pump.operating_head == pytest.approx(head, rel=1e-9)
    assert not [f.code for f in state.flags if f.component_id == "PU"]  # a valid running point


@pytest.mark.parametrize("static", [29.5, 30.0])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_every_shape_runs_at_its_running_point(shape: str, static: float) -> None:
    """At the shutoff head less 0.5 m and at the shutoff head itself, where closed the head
    across the pump, the static head, is within its shutoff head: each curve runs at its one
    running point within its points, above the shutoff head and within its highest point. On
    'two_maxima' Newton's default start lands on a reverse root of the rising start tangent,
    which the open state solved again from zero flow does not (``_no_fixed_point``'s retry; and
    where that retry leaves it at zero flow, the solve from its curve's highest point's flow,
    method 1.6.6)."""
    points = SHAPES[shape]
    h2 = H_R1 + static
    [q] = running_points(points, h2)
    head = pump_head(points, q)
    peak = max(h for _, h in points)
    assert 30.0 + HTOL < head <= peak + HTOL
    state = solve_line(points, h2)
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert pump.status == "running"
    assert pump.operating_flow == pytest.approx(q, rel=1e-9)
    assert pump.operating_head == pytest.approx(head, rel=1e-9)


KERNEL_PROBE = """
import ctypes, glob, json, os, sys
import scipy
from opensolve_pipe.services.solver import solve_project
from tests.reference.derivations_messages_a2 import PumpLine
def core():
    where = os.path.join(os.path.dirname(scipy.__file__), os.pardir, "scipy.libs")
    for lib in glob.glob(os.path.join(where, "*openblas*")):
        name = getattr(ctypes.CDLL(lib), "scipy_openblas_get_corename", None)
        if name is not None:
            name.restype = ctypes.c_char_p
            return name().decode()
    return None
points = tuple(tuple(p) for p in json.loads(sys.argv[1]))
state = solve_project(PumpLine(points, float(sys.argv[2])).project())
pump = state.pump_results["PU"]
print(json.dumps([core(), state.converged, pump.status, pump.operating_flow]))
"""
"""Solves the PumpLine in a process of its own, so that OPENBLAS_CORETYPE chooses its kernels, and
reports the core SciPy's OpenBLAS ran (the sparse LU of the inner solve, ``gga.py``), or None."""


def avx2() -> bool:
    """Whether this is Linux on an x86-64 processor with AVX2, where OpenBLAS's Haswell kernels
    can be forced (OpenBLAS runs a forced core without checking that the processor has it)."""
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        return False
    flags = re.search(r"^flags\s*:(.*)$", Path("/proc/cpuinfo").read_text(), re.MULTILINE)
    return flags is not None and "avx2" in flags.group(1).split()


@pytest.mark.parametrize("shape", ["drooping", "two_maxima"])
def test_a_static_head_at_the_shutoff_head_runs_whatever_the_math_kernels(shape: str) -> None:
    """R2 at 32 m puts the static head exactly at the 30 m shutoff head (round inputs). Two flows
    balance the pump there: its forward running point, and zero flow, where H(0) = 30 m is the
    static head and no pipe loses anything. The curve leaves zero flow faster than the system head
    does (SciPy's PCHIP slope at Q = 0 against the pipes' laminar slope, Darcy–Weisbach with
    fluids' friction_laminar), so a pump at zero flow there runs on: it is no state it keeps.
    Newton's step from zero flow is decided by the linear solve's last bits, and on 1.6.5 OpenBLAS's
    AVX2 (Haswell) kernels reported the two-maxima pump running at 0.0 m³/s where the default
    kernels gave its running point (CI's runners split, ccirone2/opensolve-pipe#299): on that
    curve the first solve reaches a reverse root, and the retry solves the open state again from
    zero flow. Since 1.6.6 a retried pump left open at zero flow is solved once more from its
    curve's highest point's flow (``status._forward_flow``): the running point, with either
    kernels."""
    points = SHAPES[shape]
    h2 = H_R1 + 30.0
    flows, heads = zip(*points, strict=True)
    curve = PchipInterpolator(flows, heads)
    assert float(curve(0.0)) == h2 - H_R1  # zero flow balances it at the shutoff head
    q_lam = 1.0e-6  # m³/s: laminar in both pipes (Re ≈ 13)
    v = q_lam / (math.pi * D * D / 4.0)
    reynolds = v * D / NU
    assert reynolds < 2000.0
    system_slope = (
        sum(friction_laminar(reynolds) * (length / D) * v * v / (2.0 * g) for length in (L1, L2))
        / q_lam
    )
    assert float(curve.derivative()(0.0)) > 100.0 * system_slope  # the pump leaves zero flow
    [q] = running_points(points, h2)  # the forward running point
    ran: dict[str | None, str | None] = {}
    for kernels in (None, "Haswell") if avx2() else (None,):
        env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_CORETYPE"}
        if kernels is not None:
            env["OPENBLAS_CORETYPE"] = kernels
        api = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (env.get("PYTHONPATH"), api) if p)
        done = subprocess.run(
            [sys.executable, "-c", KERNEL_PROBE, json.dumps(points), repr(h2)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        core, converged, status, flow = json.loads(done.stdout.strip().splitlines()[-1])
        ran[kernels] = core
        assert (converged, status) == (True, "running"), (kernels, core, done.stdout)
        assert flow == pytest.approx(q, rel=1e-9), (kernels, core, flow)
    if ran.get("Haswell") != "Haswell":  # no AVX2 here, or no OpenBLAS that says which core ran
        pytest.skip(f"OpenBLAS's Haswell kernels did not run here (cores run: {ran})")


def test_a_forward_solve_that_does_not_converge_leaves_the_1_6_5_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Method 1.6.6 (``status.run_outer_loop``): where the solve from a retried pump's forward start
    ends without converging, the loop runs again without that step, exactly as on 1.6.5, and that
    answer stands, its counts those of both runs (every inner solve counted, review H2). The
    two-maxima line at speed 0.8 with L1 50 m and L2 100 m, its static head the shutoff head
    s²·30 m: its retry leaves PU at zero flow with either kernels, and the solve from s·x_peak runs
    it at its running point (brentq on the line's own head balance). With the forward start made a
    reverse flow, that solve ends with the statuses oscillating, and the answer is 1.6.5's loop's
    own (``_outer_loop`` with no forward step): PU open at zero flow.

    Since method 1.6.7 the retry of this one pump is searched for the first crossing of its head
    balance (``status._first_running_point``; ``test_first_running_point``), which starts it at
    its running point; here the search finds none (patched), so its retry is 1.6.6's: the run in
    which no search found a crossing is 1.6.6's loop's own (``run_outer_loop``)."""
    s = 0.8
    points = SHAPES["two_maxima"]
    h2 = H_R1 + s * s * 30.0
    project = PumpLine(points, h2, speed=s, l1=50.0, l2=100.0).project()
    fluid = fluid_properties(project.fluid)
    options = project.settings.solver_options

    def solve() -> solver_status.OuterLoopResult:
        built = build_network(project, fluid)
        return solver_status.run_outer_loop(
            built, tolerance=options.tolerance, max_iterations=options.max_iterations
        )

    def pump_flow(outcome: solver_status.OuterLoopResult) -> float:
        return float(outcome.gga.flows[outcome.controls["PU"].link])

    real = solver_status._outer_loop
    runs: list[tuple[bool, solver_status.OuterLoopResult]] = []

    def watched(built: Any, **kwargs: Any) -> solver_status.OuterLoopResult:
        outcome = real(built, **kwargs)
        runs.append((kwargs["forwarded"] is not None and bool(kwargs["forwarded"]), outcome))
        return outcome

    searched: list[str] = []

    def nothing_found(built: Any, pump_id: str, **kwargs: Any) -> tuple[None, int]:
        searched.append(pump_id)
        return None, 0

    monkeypatch.setattr(solver_status, "_first_running_point", nothing_found)
    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    forward = solve()
    assert searched == ["PU"]  # its retry was searched, and the search found nothing
    assert [stepped for stepped, _ in runs] == [True]  # the forward step was taken
    assert forward.converged, forward.message
    scaled = tuple((s * q, s * s * h) for q, h in points)  # the curve at speed s (affinity)
    [q] = running_points(scaled, h2, (50.0, 100.0))
    assert pump_flow(forward) == pytest.approx(q, rel=1e-9)

    runs.clear()
    monkeypatch.setattr(solver_status, "_forward_flow", lambda built, pump_id: -0.05)
    fallback = solve()
    assert [stepped for stepped, _ in runs] == [True, False]
    first, rerun = runs[0][1], runs[1][1]
    assert not first.converged
    assert OSCILLATE in first.message, first.message
    assert fallback is rerun
    assert fallback.converged, fallback.message
    assert fallback.controls["PU"].status is solver_status.Status.OPEN
    assert abs(pump_flow(fallback)) <= solver_status.QTOL
    plain = real(
        build_network(project, fluid),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=None,
        warm=None,
        open_valves=False,
        held_open=(),
        forced_links=None,
        forwarded=None,
    )
    assert np.array_equal(fallback.gga.flows, plain.gga.flows)
    assert np.array_equal(fallback.gga.heads, plain.gga.heads)
    assert {c: k.status for c, k in fallback.controls.items()} == {
        c: k.status for c, k in plain.controls.items()
    }
    inner = first.inner_iterations + plain.inner_iterations
    outer = first.outer_iterations + plain.outer_iterations
    assert (fallback.inner_iterations, fallback.outer_iterations) == (inner, outer)
    assert fallback.message == f"converged: {inner} Newton iterations in {outer} outer iteration(s)"


def test_the_rerun_keeps_the_callers_forced_flows(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fallback's rerun (``status.run_outer_loop``, method 1.6.6) solves the same problem as
    the run before it: a system-curve point's forced flow stays forced. Two separate lines: PA, the
    two-maxima line of the test above (speed 0.8, L1 50 m, L2 100 m, its static head the shutoff
    head), its forward start made a reverse flow so that the fallback runs, and PB on the drooping
    curve to a 25 m rise, its flow forced at 0.01 m³/s as for a point of its system curve. The
    answer equals 1.6.5's loop's own with the same forced flow, PB at 0.01 m³/s; a rerun without
    the caller's arguments would report PB's own running point there. The search for PA's first
    crossing (method 1.6.7) finds none here (patched), so PA's retry is 1.6.6's, and no solve at a
    fixed flow of its own joins the runs the watch sees (``test_first_running_point`` has the
    search's own forced solves)."""
    s = 0.8
    lines = (
        ("1", "PA", "CA", H_R1 + s * s * 30.0, 50.0, 100.0),
        ("2", "PB", "CB", H_R1 + 25.0, 10.0, 20.0),
    )
    components: list[Any] = []
    connections: list[Any] = []
    for n, pid, cid, h_out, l_in, l_out in lines:
        components += [
            reservoir(f"RS{n}", 0.0, H_R1),
            pump_component(pid, 0.0, cid, speed=s if pid == "PA" else 1.0),
            reservoir(f"RD{n}", 0.0, h_out),
        ]
        connections += [
            Line(D, l_in).connect(f"LS{n}", f"RS{n}:port_1", f"{pid}:suction"),
            Line(D, l_out).connect(f"LD{n}", f"{pid}:discharge", f"RD{n}:port_1"),
        ]
    project = make_project(
        "two-lines",
        "Two pump lines, one at its shutoff head (method 1.6.6's fallback)",
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[pump_curve("CA", SHAPES["two_maxima"]), pump_curve("CB", DROOPING)],
    )
    fluid = fluid_properties(project.fluid)
    options = project.settings.solver_options
    forced = {"PB": 0.01}
    real = solver_status._outer_loop
    runs: list[bool] = []

    def watched(built: Any, **kwargs: Any) -> solver_status.OuterLoopResult:
        assert kwargs["forced_flows"] == forced  # both runs solve the caller's problem
        outcome = real(built, **kwargs)
        runs.append(kwargs["forwarded"] is not None and bool(kwargs["forwarded"]))
        return outcome

    searched: list[str] = []

    def nothing_found(built: Any, pump_id: str, **kwargs: Any) -> tuple[None, int]:
        assert kwargs["forced"] == forced  # the search, too, solves the caller's problem
        searched.append(pump_id)
        return None, 0

    monkeypatch.setattr(solver_status, "_first_running_point", nothing_found)
    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    monkeypatch.setattr(solver_status, "_forward_flow", lambda built, pump_id: -0.05)
    fallback = solver_status.run_outer_loop(
        build_network(project, fluid),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=forced,
    )
    assert searched == ["PA"]  # PA's retry was searched, and the search found nothing
    assert runs == [True, False]  # the forward step was taken, did not converge, and the rerun ran
    assert fallback.converged, fallback.message
    plain = real(
        build_network(project, fluid),
        tolerance=options.tolerance,
        max_iterations=options.max_iterations,
        forced_flows=forced,
        warm=None,
        open_valves=False,
        held_open=(),
        forced_links=None,
        forwarded=None,
    )
    assert np.array_equal(fallback.gga.flows, plain.gga.flows)
    assert np.array_equal(fallback.gga.heads, plain.gga.heads)
    pb = fallback.controls["PB"].link
    assert float(fallback.gga.flows[pb]) == pytest.approx(0.01, rel=1e-12)
    assert abs(float(fallback.gga.flows[fallback.controls["PA"].link])) <= solver_status.QTOL


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_cs2_band_stays_at_no_flow(shape: str) -> None:
    """R2 at 32.3 m: the static head, 30.3 m, is above the shutoff head, so the closed state
    holds and EPANET 2.2's rule keeps the pump at no flow (loose ends CS-2, the owner's answer
    B2), although running points exist on the curve."""
    state = solve_line(SHAPES[shape], 32.3)
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert pump.status == "no_flow"
    assert pump.operating_head == pytest.approx(32.3 - H_R1, abs=1e-9)
    assert not any("rises above its shutoff head" in item for item in pumps_section(state)[0])


def test_a_running_point_above_the_highest_point_is_not_held() -> None:
    """The rising curve at a static head of 28 m: its running point lies beyond its last point,
    on the rising end tangent, above the curve's highest point (33 m). No pump is held there:
    the solve ends not converged with 1.6.4's words."""
    points = SHAPES["rising"]
    h2 = H_R1 + 28.0
    flows, heads = zip(*points, strict=True)
    slope = float(PchipInterpolator(flows, heads).derivative()(flows[-1]))

    def beyond(q: float) -> float:  # the end tangent past the last point
        return (
            heads[-1] + slope * (q - flows[-1]) - (h2 - H_R1 + pipe_loss(q, L1) + pipe_loss(q, L2))
        )

    assert not running_points(points, h2)
    q = brentq(beyond, flows[-1], 2.0 * flows[-1], xtol=1.0e-15)
    assert heads[-1] + slope * (q - flows[-1]) > max(heads) + HTOL
    state = solve_line(points, h2)
    assert not state.converged
    assert state.convergence.message.endswith(OSCILLATE)


def test_the_held_pump_states_true_inequalities() -> None:
    """CLAUDE.md D10: the trace states the inequalities that hold at the solved state (the
    running note's 'within its shutoff head' would be false), and the methods summary says what
    was done, only in a solve in which a pump was held."""
    h2 = 31.5
    [q] = running_points(DROOPING, h2)
    head = pump_head(DROOPING, q)
    state = solve_line(DROOPING, h2)
    assert state.converged, state.convergence.message
    [note] = [n for n in notes(state) if n.startswith("Running")]
    assert note.startswith(
        f"Running above its shutoff head: EGL_d − EGL_s = {head:.10g} m > s² H₀(0) + Htol = "
        "30.0001 m, which EPANET 2.2's pumpstatus would close"
    )
    static = f"{h2 - H_R1:.10g}"  # closed, the head across it is the static head
    assert (
        "closed, with every other element's status as solved, the head across it at zero flow "
        f"is within its shutoff head, EGL_d − EGL_s = {static} m ≤ s² H₀(0) = 30 m, so its rule "
        "re-opens it"
    ) in note
    assert (
        f"EGL_d − EGL_s = {head:.10g} m ≤ s² H₀,max + Htol = 31.0001 m (at s Q₀,peak = 0.01 m³/s)"
    ) in note
    assert f"Q = {q:.10g} m³/s ≥ −Qtol" in note
    assert "CLAUDE.md D9: a deliberate departure from EPANET 2.2" in note
    items, references = pumps_section(state)
    [held] = [item for item in items if "rises above its shutoff head" in item]
    assert "(this solve: PU)" in held
    assert any("decision D9" in r for r in references)

    normal = solve_line(DROOPING, 30.0)  # static 28 m: running within its shutoff head
    assert normal.converged
    assert any(
        n.startswith("Running: the head across the pump stays within") for n in notes(normal)
    )
    items, references = pumps_section(normal)
    assert not any("rises above its shutoff head" in item for item in items)
    assert not any("decision D9" in r for r in references)


@pytest.mark.parametrize(
    ("held", "words"),
    [
        (
            (None, True, (), ("T1",)),
            "closed, with every other element's status as solved, the losses of T1 still change "
            f"after {solver_status.MAX_OUTER_ITERATIONS} solves, so no closed state of it is "
            "shown to hold. It runs, the state that holds:",
        ),
        (
            (None, False, ()),
            "closed, with every other element's status as solved, the network's solve does not "
            "converge, so no closed state of it is shown to hold. It runs, the state that holds:",
        ),
        (
            (None, True, ("PU",)),
            "closed, with every other element's status as solved, a side of it has no solved "
            "head and its rules re-open it at every head that side can take "
            "(status.zero_flow_openings). Its rule has no state it can keep",
        ),
    ],
)
def test_the_note_says_why_a_closed_state_was_not_taken(
    monkeypatch: pytest.MonkeyPatch, held: tuple[Any, ...], words: str
) -> None:
    """The closed-state check's other outcomes (``status.HeldPump``: no head, whether that solve
    converged, the elements whose rules change, the branches whose losses did not settle),
    substituted on the drooping line, give their own words (the check itself is
    ``test_a_closed_state_that_holds_is_taken``)."""
    check = solver_status._closed_state_holds
    record = solver_status.HeldPump(*held)

    def substitute(*args: Any, **kwargs: Any) -> solver_status.ClosedTrial:
        return check(*args, **kwargs)._replace(holds=False, held=record)

    monkeypatch.setattr(solver_status, "_closed_state_holds", substitute)
    state = solve_line(DROOPING, 31.5)
    assert state.converged
    [note] = [n for n in notes(state) if n.startswith("Running above its shutoff head")]
    assert words in note


# --------------------------------------------------------------------------- pumps in parallel

DATA = Path(__file__).parent / "data" / "held_pumps"


def _load(name: str) -> Project:
    record: dict[str, Any] = json.loads((DATA / f"{name}.json").read_text())
    return Project.model_validate(record["project"])


def _shutoff_and_peak(project: Project, pump_id: str) -> tuple[float, float]:
    """(s² H₀(0), s² × the highest point's head) from the curve's points (its first at Q = 0)."""
    [pump] = [c for c in project.components if isinstance(c, Pump) and c.id == pump_id]
    [curve] = [c for c in project.pump_library if c.id == pump.curve_id]
    assert curve.points[0].flow == 0.0
    s2 = pump.speed**2
    return s2 * curve.points[0].head, s2 * max(p.head for p in curve.points)


def _head_across(state: SolvedState, pump_id: str) -> float:
    nodes = state.node_results
    return nodes[f"{pump_id}:discharge"].egl - nodes[f"{pump_id}:suction"].egl


def _energy_problems(project: Project, state: SolvedState) -> dict[str, float]:
    flows = {cid: link.flow for cid, link in state.link_results.items()}
    egl = {key: node.egl for key, node in state.node_results.items()}
    residuals = nc.energy_residuals(project, flows, egl, nc.our_model(project))
    return {cid: r for cid, r in residuals.items() if abs(r) > 1.0e-6}


def test_a_closed_state_that_holds_is_taken() -> None:
    """Two pumps in parallel (random network 50647): the loop holds both running, PU1 above its
    shutoff head. With PU1 closed and PU2 as solved, the head across PU1 at zero flow is above
    its shutoff head and every other rule keeps its status: that closed state holds, so EPANET
    2.2's rule closes PU1 (the owner's CS-2 choice) and the loop goes on with PU2 alone, which
    is held: closed, the static head across it is within its shutoff head."""
    project = _load("parallel_50647")
    state = solve_project(project)
    assert state.converged, state.convergence.message
    assert not _energy_problems(project, state)
    assert state.pump_results["PU1"].status == "no_flow"
    shutoff, _ = _shutoff_and_peak(project, "PU1")
    assert _head_across(state, "PU1") > shutoff  # EPANET 2.2's rule keeps it closed
    pump = state.pump_results["PU2"]
    assert pump.status == "running"
    assert pump.operating_flow > 0.0
    shutoff, peak = _shutoff_and_peak(project, "PU2")
    assert shutoff + HTOL < _head_across(state, "PU2") <= peak + HTOL  # held: above, within
    [note] = [n for n in notes(state, "PU2") if n.startswith("Running")]
    assert note.startswith("Running above its shutoff head")
    assert "so its rule re-opens it" in note


def test_a_closed_state_that_moves_another_pump_is_not_taken() -> None:
    """Two pumps in parallel (random network 51221): PU1 is held running above its shutoff head.
    Closed, its own rule would keep it closed, but PU2 alone would run beyond its curve's
    highest point, where its rule closes it: that closed state does not hold, and no other state
    of the two pumps does. Both run, PU2 within its shutoff head (EPANET 2.2's rule)."""
    project = _load("parallel_51221")
    state = solve_project(project)
    assert state.converged, state.convergence.message
    assert not _energy_problems(project, state)
    for pump_id in ("PU1", "PU2"):
        assert state.pump_results[pump_id].status == "running"
        assert state.pump_results[pump_id].operating_flow > 0.0
    shutoff, peak = _shutoff_and_peak(project, "PU1")
    assert shutoff + HTOL < _head_across(state, "PU1") <= peak + HTOL
    shutoff2, _ = _shutoff_and_peak(project, "PU2")
    assert _head_across(state, "PU2") <= shutoff2 + HTOL
    [note] = [n for n in notes(state, "PU1") if n.startswith("Running")]
    found = re.search(
        r"its own rule would keep it closed, EGL_d − EGL_s = ([0-9.]+) m > s² H₀\(0\) = "
        r"([0-9.]+) m, but the rules of PU2 change their statuses there",
        note,
    )
    assert found is not None, note
    closed, stated = float(found.group(1)), float(found.group(2))
    assert stated == pytest.approx(shutoff, rel=1e-9)
    assert closed > shutoff


STATIONS = {
    "crane_released_16": "a closed trial with the running state's tee K values",
    "crane_untested_29_5": "cycle states solved while the tees' losses settled",
    "ideal_both_held_29_5": "two pumps held at once, from a state with one closed",
    "crane_backtrack_c37": "a backtrack to a split recorded before the hold",
}
"""Two pumps in parallel on drooping curves (the reviews of loose ends C, findings I2-1 to I2-3
and H1): the first 1.6.5 build ended not converged on each, through the path named, although a
state the rules keep exists (found by the review with one pump off, or for c37 with both held)."""


@pytest.mark.parametrize("name", sorted(STATIONS))
def test_a_parallel_station_reaches_a_state_its_rules_keep(name: str) -> None:
    """Every pump is either running at forward flow within its curve's highest point (held, with
    its note, where above its shutoff head) or at no flow with the head across it above its
    shutoff head, where EPANET 2.2's rule keeps it closed; every element's energy law holds (the
    reference's own laws, ``network_check``). The heads are compared with the curve's points
    (test inputs), not with any solver value."""
    project = _load(name)
    state = solve_project(project)
    assert state.converged, f"{STATIONS[name]}: {state.convergence.message}"
    assert not _energy_problems(project, state)
    running = 0
    for pump_id, pump in sorted(state.pump_results.items()):
        shutoff, peak = _shutoff_and_peak(project, pump_id)
        head = _head_across(state, pump_id)
        if pump.status == "running":
            running += 1
            assert pump.operating_flow > 0.0, (pump_id, pump.operating_flow)
            assert head <= peak + HTOL, (pump_id, head, peak)
            if head > shutoff + HTOL:
                [note] = [n for n in notes(state, pump_id) if n.startswith("Running")]
                assert note.startswith("Running above its shutoff head"), note
        else:
            assert pump.status == "no_flow", (pump_id, pump.status)
            assert head > shutoff, (pump_id, head, shutoff)  # closed holds by EPANET 2.2's rule
    assert running >= 1


def test_a_closed_trial_that_does_not_hold_leaves_the_loop_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The closed-state check updates copies of the Crane tees' trackers, but solves with the
    network's own leg laws (``status._closed_state_holds``). Where closed does not hold, the
    held state stands: every tracker (its K values in use, its history, its final correlation)
    and every leg law are as before the trial. The first fix of the review put the laws back
    through ``_apply``, which also records a change: it appended to each history and dropped
    each final correlation the results report."""
    check = solver_status._closed_state_holds
    seen: list[str] = []

    def snapshot(built: Any, branches: dict[str, Any]) -> dict[str, Any]:
        laws = {
            leg: dict(vars(built.network.links[leg].law))
            for tracker in branches.values()
            for leg in tracker.geometry.legs.values()
        }
        trackers = {
            bid: (t.solution, list(t.history), t.final, t.final_flows, t.held_step)
            for bid, t in branches.items()
        }
        return {"laws": laws, "trackers": trackers}

    def watched(*args: Any, **kwargs: Any) -> solver_status.ClosedTrial:
        built, branches, pump_id = args[0], args[2], args[3]
        before = snapshot(built, branches)
        out = check(*args, **kwargs)
        if not out.holds and branches:
            assert snapshot(built, branches) == before, pump_id
            seen.append(pump_id)
        return out

    monkeypatch.setattr(solver_status, "_closed_state_holds", watched)
    state = solve_project(_load("crane_released_16"))
    assert state.converged, state.convergence.message
    assert seen  # a trial with Crane tees that does not hold: the premise


@pytest.mark.parametrize("name", ["crane_released_16", "crane_untested_29_5"])
def test_the_newton_count_includes_every_solve_of_the_closed_trial(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The solve reports its Newton iterations summed over every inner solve it ran (the
    convergence message and the methods summary's "This solve" line), the closed-state
    trial's included: since the trial solves until the tees' losses settle, it can run several
    (the second review of loose ends C, H2: the first fix counted only the trial's last)."""
    real = solver_status.solve_gga
    ran: list[int] = []

    def counted(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        ran.append(result.iterations)
        return result

    trials: list[int] = []
    check = solver_status._closed_state_holds

    def watched(*args: Any, **kwargs: Any) -> Any:
        before = len(ran)
        out = check(*args, **kwargs)
        trials.append(len(ran) - before)
        return out

    monkeypatch.setattr(solver_status, "solve_gga", counted)
    monkeypatch.setattr(solver_status, "_closed_state_holds", watched)
    state = solve_project(_load(name))
    assert state.converged, state.convergence.message
    assert max(trials) >= 2  # a trial of several solves: the premise
    assert state.convergence.inner_iterations == sum(ran)
    assert f"converged: {sum(ran)} Newton iterations" in state.convergence.message


def test_a_closed_trial_s_round_off_decisions_are_not_the_answer_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In a run again with bridge steps, a status rule decided within the round-off of the EGLs
    keeps the run's answer from standing (``status._note_unresolved``). A closed trial's state is
    hypothetical: where it does not hold, the answer is the running state, whose own rules the run
    has recorded; where it holds, the loop goes on from it and applies every rule again. So the
    trial keeps a record of its own, as a search's solves at fixed flows do, and only its counts
    join the run's (method 1.6.8; to 1.6.7 it shared the run's record, and its decisions turned
    the converged answer away).

    The drooping line beside a plugged gate (``beside_plugged_gate``), whose first run stops at
    the gate's singular step. No network was found whose trial alone decides within round-off, so
    each rule of the trial is made to read as one that does, and nothing outside it."""
    project = beside_plugged_gate(PumpLine(DROOPING, 31.5).project())
    plain = solve_project(project)
    assert plain.converged  # by its run again: the premise
    check, decided = solver_status._closed_state_holds, solver_status._decided_within_roundoff
    real = solver_status.solve_gga
    inside, trials, solves = [False], [0], [0]

    def counted(*args: Any, **kwargs: Any) -> Any:
        if inside[0]:  # a trial's inner solve that meets one step taken and one not
            solves[0] += 1
            kwargs["bridges"].taken += 1
            kwargs["bridges"].available += 1
        return real(*args, **kwargs)

    def trial(*args: Any, **kwargs: Any) -> solver_status.ClosedTrial:
        bridges = kwargs["bridges"]
        before = list(bridges.unresolved), set(bridges.at_tie)
        counts, solves[0] = (bridges.taken, bridges.available), 0
        inside[0] = bridges.take
        trials[0] += bridges.take
        try:
            out = check(*args, **kwargs)
        finally:
            inside[0] = False
        assert (bridges.unresolved, bridges.at_tie) == before
        if bridges.take:  # its counts join the run's
            assert solves[0] >= 1
            assert (bridges.taken, bridges.available) == tuple(c + solves[0] for c in counts)
        return out

    monkeypatch.setattr(solver_status, "solve_gga", counted)
    monkeypatch.setattr(solver_status, "_closed_state_holds", trial)
    monkeypatch.setattr(
        solver_status,
        "_decided_within_roundoff",
        lambda h1, h2, rule: 1.0 if inside[0] else decided(h1, h2, rule),
    )
    state = solve_project(project)
    assert trials[0] >= 1  # a trial in the run again: the premise
    assert state.converged, state.convergence.message
    assert state.pump_results["PU"] == plain.pump_results["PU"]
