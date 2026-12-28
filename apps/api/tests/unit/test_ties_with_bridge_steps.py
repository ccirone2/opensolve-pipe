"""Where slices A and C meet: a pump at the closed tie, or searched for its first crossing, in a
run taking bridge steps (proposal solver-limits.md §4 T3 and §5 SB-1; method 1.6.7; the merge
review of slices A and C, findings 1 and 2, and its nits).

In a run taking bridge steps every status rule is checked against the round-off of the EGLs at its
element's ends (``status._note_unresolved``): where its result changes with either head moved by
r = 4ε max(|H_in|, |H_out|), the energy stop test's round-off term, the run again's answer does not
stand ('unresolved'). Two of the merged code's readings of that check threw away converged runs
again that are right:
- finding 1: a closed pump at the closed tie is decided by its rule with the tie decided, re-opened
  within the closed tie's band about its shutoff head (``status._update_controls``' ``tied``, and
  the closed tie's trigger T3), but the check read the pump's own rule, which at a typed or exact
  tie is decided within 4ε max|H| by construction;
- finding 2: the search's solves at fixed flows (``status._first_running_point``) shared the run's
  record, so a rule decided within round-off in one of those hypothetical states, which the answer
  does not rest on, kept the answer from standing.
The review of those fixes found the first only narrowly fixed (its F1 and F2, the prover's P1): a
closed rising pump's own rule at its tie, decided within round-off at a test before the one the
closed tie's trigger reads, or re-opening it at or below its shutoff head so that it is retried and
searched (T1), still kept a run again from standing, on one OpenBLAS kernel and not the other. Such
a record is now made as a closed tie's (``gga.BridgeSteps.at_tie``) wherever the head across the
pump lies within the band either way, and withdrawn where the run ends with the pump running from
the crossing its search found (``status._settle_ties``); it is kept where the pump ends closed, or
open with no search behind it.

Expected values are never the solver's (CLAUDE.md D8): a line's first stable root by brentq on
SciPy's PCHIP against Darcy–Weisbach with fluids' Colebrook (``test_first_running_point``'s
helpers, the reference cases' derivation), an independent solve of the same network with the gate
open or without it, or a closed form written out here. Networks are test inputs (the merge review's
scripts tie_connected.py, tie_plus_plug.py, forced_records.py and far_deadhead.py, and its fixes'
review's tie_tested_twice.py, typed_ties.py, kernel_split.py and repro_exact_tie.py, written out).
"""

import dataclasses
import functools
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import fluids.fittings
import pytest
from fluids.constants import g
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.solver import gga as solver_gga
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver import status as solver_status
from opensolve_pipe.services.solver.gga import ENERGY_ROUNDOFF, SINGULAR, BridgeSteps
from opensolve_pipe.services.solver.methods import BRIDGE_STEPS, runs_counted
from opensolve_pipe.services.solver.status import Status
from tests.reference.case_format import (
    assigned_flow,
    check_valve,
    connect,
    custom_fluid,
    custom_pipe,
    flow_coefficient,
    ideal_tee,
    isolation_valve,
    make_project,
    plug,
    pump_curve,
    reservoir,
)
from tests.reference.case_format import pump as pump_component
from tests.reference.derivations_messages_a2 import DROOPING, FLUID_NAME, H_R1, MU, RHO, PumpLine
from tests.unit.test_first_running_point import (
    CLOSED_TIE_SPEED,
    CLOSED_TIES,
    ROUGHNESS,
    SEARCHED,
    T_7_1,
    T_7_1_LEVELS,
    TIE,
    TWO_MAXIMA,
    D,
    Searches,
    first_stable_roots,
    network,
    outer_loop,
    pumps_section,
    scaled,
)
from tests.unit.test_pump_above_shutoff import avx2

GATE_OPEN = 1000.0
"""Cv of an open gate on 0.1 m (test input)."""
GATE_NEARLY_CLOSED = 1.0e-6
"""Cv of a nearly closed gate on 0.1 m (test input): c = K/(2 g A²) of about 1.77e20 s²/m⁵ (fluids'
Cv_to_K), whose weight 1/(dh/dQ) is lost in rounding beside the pipes' (proposal §5 SB-1)."""
RELATIVE, HEAD_FLOOR, FLOW_FLOOR = 0.005, 0.01, 1.0e-9
"""CLAUDE.md D6: within 0.5 % of the reference or 0.01 m of head, whichever is looser; flows
within 0.5 % or 1e-9 m³/s, the suite's floor (``tests/reference/test_boundary_head_bounds``)."""


def within_d6(value: float, reference: float, floor: float) -> bool:
    return abs(value - reference) <= max(RELATIVE * abs(reference), floor)


def pipe(cid: str, a: str, b: str, length: float = 10.0) -> Any:
    return connect(cid, a, b, [custom_pipe(D, length, ROUGHNESS)])


def gate(cid: str, cv: float) -> Any:
    return isolation_valve(cid, 0.0, "gate", resistance=flow_coefficient("Cv", cv), nominal_size=D)


def first_run(project: Project) -> solver_status.OuterLoopResult:
    """The run of steps 1 to 3 alone, taking no bridge step (``run_outer_loop`` with a record that
    takes none), whose answer stands where no run again does."""
    return outer_loop(project, bridges=BridgeSteps(take=False))


def bridged_pass(project: Project) -> tuple[solver_status.OuterLoopResult, BridgeSteps]:
    """Steps 1 to 3 taking bridge steps, as the run again runs them, and their record."""
    steps = BridgeSteps(take=True)
    return outer_loop(project, bridges=steps), steps


def bridge_item(state: SolvedState) -> str:
    """The methods item of a solve run again with bridge steps (``methods._bridge_items``)."""
    items = [i for s in state.trace.methods.sections for i in s.items if i.startswith(BRIDGE_STEPS)]
    assert len(items) == 1, items
    return items[0]


def with_plug(project: Project, cv: float = GATE_NEARLY_CLOSED) -> Project:
    """``project`` beside a part of its own: R3 (10 m) → L8 10 m → V8 (a gate at Cv ``cv``) → L9
    10 m → a plug P8, the run again's simplest case (proposal §5 SB-1: no flow, every EGL 10 m)."""
    components = [
        *project.components,
        reservoir("R3", 0.0, 10.0, nominal_size=D),
        gate("V8", cv),
        plug("P8", 0.0, nominal_size=D),
    ]
    connections = [
        *project.connections,
        pipe("L8", "R3:port_1", "V8:inlet"),
        pipe("L9", "V8:outlet", "P8:port_1"),
    ]
    return project.model_copy(update={"components": components, "connections": connections})


def plug_part(cv: float = GATE_NEARLY_CLOSED) -> Project:
    """``with_plug``'s part alone."""
    return make_project(
        "plug-part",
        "A nearly closed gate before a plug (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        [
            reservoir("R3", 0.0, 10.0, nominal_size=D),
            gate("V8", cv),
            plug("P8", 0.0, nominal_size=D),
        ],
        [pipe("L8", "R3:port_1", "V8:inlet"), pipe("L9", "V8:outlet", "P8:port_1")],
    )


def _frames() -> list[Any]:
    """The calling frames, innermost first."""
    frame = sys._getframe(1)
    frames: list[Any] = []
    while frame is not None:
        frames.append(frame)
        frame = frame.f_back
    return frames


def same_within_d6(whole: SolvedState, part: SolvedState) -> None:
    """Every EGL and link flow of ``part`` equals ``whole``'s within D6."""
    for key, node in part.node_results.items():
        assert within_d6(whole.node_results[key].egl, node.egl, HEAD_FLOOR), key
    for key, link in part.link_results.items():
        assert within_d6(whole.link_results[key].flow, link.flow, FLOW_FLOOR), key


# --------------------------------------------------------------------------- finding 1


def tie_beside_gate(cv: float) -> Project:
    """The merge review's tie_connected.py: t_7_1 (R1 5.711 m → L1 2 m → PU → R2 25.411 m) with an
    ideal tee T1 splitting its 100 m discharge pipe into L2 50 m and L3 50 m, the tee's branch
    through L4 10 m, a gate V9 at Cv ``cv`` and L5 10 m to a plug PL: the closed tie (T3) and the
    run again with bridge steps in one connected network. The branch is a dead end, so it carries
    no flow, and an ideal tee has no fitting loss ('as EPANET models junctions', the model's
    description), so the line's own head balance is t_7_1's on 2 m + 100 m of pipe."""
    h1, h2 = T_7_1_LEVELS
    return make_project(
        "tie-gate",
        "A closed tie and a gate before a plug (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        [
            reservoir("R1", 0.0, h1, nominal_size=D),
            pump_component("PU", 0.0, "C1", nominal_size=D),
            ideal_tee("T1", 0.0, nominal_size=D),
            reservoir("R2", 0.0, h2, nominal_size=D),
            gate("V9", cv),
            plug("PL", 0.0, nominal_size=D),
        ],
        [
            pipe("L1", "R1:port_1", "PU:suction", 2.0),
            pipe("L2", "PU:discharge", "T1:run_inlet", 50.0),
            pipe("L3", "T1:run_outlet", "R2:port_1", 50.0),
            pipe("L4", "T1:branch", "V9:inlet"),
            pipe("L5", "V9:outlet", "PL:port_1"),
        ],
        pump_library=[pump_curve("C1", T_7_1)],
    )


def test_a_closed_tie_beside_a_nearly_closed_gate_converges_on_its_run_again() -> None:
    """Finding 1 (tie_connected.py). With V9 nearly closed the first run ends on a singular step
    (V9's weight lost in rounding), and the run again with bridge steps converges with PU re-opened
    at the closed tie and held at its crossing. Its closed state's rule sees 25.411 − 5.711 =
    19.700000000000003 m across it, one ulp above its 19.7 m shutoff head: its own rule (CLOSED →
    OPEN if EGL_d − EGL_s ≤ s² H₀(0)) is decided within r = 4ε × 25.411 m, about 2.26e-14 m, but
    the pump's status is decided by its rule with the tie decided, which re-opens it within the
    closed tie's band (1e-9 m), whose edge lies 1e-9 m from that head, far beyond r. So the run
    again's answer stands (as merged, 'unresolved': the first run's singular message stood).

    Expected: the same network with V9 open (Cv 1000), an independent solve, and the line's first
    stable root by brentq on its own PCHIP and Colebrook, t_7_1's (0.008849868734509946 m³/s, the
    reference case ``rp.SLICE_A_CASES``). Measured (recorded, not asserted, D13): PU at
    0.008849868734518672 m³/s, the open gate's 0.008849868734504749, 1.6e-12 apart relative."""
    h1, h2 = T_7_1_LEVELS
    project = tie_beside_gate(GATE_NEARLY_CLOSED)
    first = first_run(project)
    assert not first.converged  # the premise: the first run ends on V9's singular step
    assert first.message.startswith(SINGULAR), first.message
    assert "'V9'" in first.message, first.message
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert outcome.bridge_rerun == "converged"
    assert outcome.bridge_unresolved == ()
    assert set(outcome.closed_ties) == {"PU"}  # re-opened at the closed tie (T3) ...
    assert set(outcome.held_pumps) == {"PU"}  # ... and held at its crossing
    state = solve_project(project)
    assert state.converged, state.convergence.message
    pump = state.pump_results["PU"]
    assert pump.status == "running"
    opened = solve_project(tie_beside_gate(GATE_OPEN))
    assert opened.converged, opened.convergence.message
    reference = opened.pump_results["PU"].operating_flow
    root = first_stable_roots(T_7_1, H_R1 + (h2 - h1), (2.0, 100.0))[0]
    assert within_d6(pump.operating_flow, reference, FLOW_FLOOR)
    assert within_d6(pump.operating_flow, root, FLOW_FLOOR)
    assert within_d6(reference, root, FLOW_FLOOR)
    assert abs(state.valve_results["V9"].flow) <= FLOW_FLOOR  # a dead end
    for key in ("PU:suction", "PU:discharge", "T1:branch", "V9:inlet", "V9:outlet", "PL:port_1"):
        assert within_d6(state.node_results[key].egl, opened.node_results[key].egl, HEAD_FLOOR)
    assert "converged, and that answer stands" in bridge_item(state)


TIE_LINES = {
    "t_7_1": (T_7_1, T_7_1_LEVELS, (2.0, 100.0), 1.0),
    "two_maxima_1e-10": (TWO_MAXIMA, (H_R1, TIE + 1.0e-10), (2.0, 2.0), 1.0),
}
"""Closed ties that the closed tie's trigger re-opens, as in tie_plus_plug.py: the curve's points,
R1's and R2's levels, the pipes' lengths and the speed. t_7_1: typed levels one ulp above its
shutoff head; the two-maxima line 1e-10 m above the tie, a genuine offset within the band
(``test_first_running_point``). tie_plus_plug.py's third line, rl_110, meets its tie otherwise
beside the plug, an exact tie at which its own rule re-opens the pump, retried and searched
(``test_an_exact_tie_decided_by_its_search_converges_on_its_run_again``)."""


@pytest.mark.parametrize("name", sorted(TIE_LINES))
def test_a_closed_tie_beside_a_plugged_gate_keeps_each_parts_own_answer(name: str) -> None:
    """Finding 1 (tie_plus_plug.py): a closed tie and, in a part of its own, a nearly closed gate
    before a plug. Each part alone converges (the plug part on its run again); as merged, together
    they did not: the run again rested on the pump's own rule at the tie ('unresolved'). Now the
    whole converges on its run again, and each part's EGLs and flows equal its own answer within
    D6, PU at its line's first stable root (brentq on PCHIP against Colebrook)."""
    points, (h1, h2), lengths, s = TIE_LINES[name]
    line = network(points, h2, *lengths, speed=s, h1=h1)
    whole = with_plug(line)
    outcome = outer_loop(whole)
    assert outcome.converged, outcome.message
    assert (outcome.bridge_rerun, outcome.bridge_unresolved) == ("converged", ())
    assert set(outcome.closed_ties) == {"PU"}
    state = solve_project(whole)
    alone = solve_project(line)
    part = solve_project(plug_part())
    for solved in (state, alone, part):
        assert solved.converged, solved.convergence.message
    same_within_d6(state, alone)
    same_within_d6(state, part)
    assert state.pump_results["PU"].status == alone.pump_results["PU"].status == "running"
    root = first_stable_roots(scaled(points, s), H_R1 + (h2 - h1), lengths)[0]
    assert within_d6(state.pump_results["PU"].operating_flow, root, FLOW_FLOOR)
    assert state.valve_results["V8"].flow == pytest.approx(0.0, abs=FLOW_FLOOR)
    for key in ("V8:inlet", "V8:outlet", "P8:port_1"):
        assert within_d6(state.node_results[key].egl, 10.0, HEAD_FLOOR)


def beside(*parts: tuple[str, Project]) -> Project:
    """Independent parts in one project (test input), each part's component, connection and curve
    ids given its tag as a suffix: no element joins two parts, and each has its own reservoirs."""
    components: list[Any] = []
    connections: list[Any] = []
    curves: list[Any] = []
    for tag, part in parts:
        ids = (
            {c.id for c in part.components}
            | {k.id for k in part.connections}
            | {c.id for c in part.pump_library}
        )

        def tagged(name: str, tag: str = tag, ids: set[str] = ids) -> str:
            return name + tag if name in ids else name

        for c in part.components:
            update = {"id": tagged(c.id)}
            if c.type == "pump":
                update["curve_id"] = tagged(c.curve_id)
            components.append(c.model_copy(update=update))
        connections += [
            k.model_copy(
                update={
                    "id": tagged(k.id),
                    "from_component_id": tagged(k.from_component_id),
                    "to_component_id": tagged(k.to_component_id),
                }
            )
            for k in part.connections
        ]
        curves += [c.model_copy(update={"id": tagged(c.id)}) for c in part.pump_library]
    return parts[0][1].model_copy(
        update={"components": components, "connections": connections, "pump_library": curves}
    )


def test_a_closed_tie_tested_closed_before_its_trigger_converges_on_its_run_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review of the merge review's fixes, F1 (its tie_tested_twice.py): t_7_1 (PUA), the hump
    line at 31.95 m (PUF, retried, T1) and a nearly closed gate before a plug, three independent
    parts. In the run again PUA is tested closed at its typed tie, one ulp above its 19.7 m shutoff
    head, and kept closed by its own rule at several convergence checks while PUF is still being
    retried, before the closed tie's trigger (T3) re-opens it at a convergence. Its first such test
    is decided within round-off (r = 4ε × 25.411 m, 2.26e-14 m) and made the record; the fix
    withdrew a record only where the trigger's own test made it, so the run again, converged with
    PUA at its crossing, did not stand ('unresolved', on both OpenBLAS kernels and on 00e71f8).
    Whichever way such a test went, re-opened (its rule, retried, T1) or kept closed (T3), the
    closed tie is decided by the pump's search, and the run ends with PUA running from the crossing
    its search found: the record is withdrawn, and the run again stands.

    Expected: the same network with the plug part's gate open (Cv 1000), an independent solve with
    no singular step (every EGL and flow within D6), and t_7_1's first stable root by brentq on its
    PCHIP and Colebrook. Measured (recorded, not asserted, D13): PUA at 0.008849868734514483 m³/s,
    PUF at 0.0330610671804367, the hump's second stable root, as in the network without the plug:
    two pumps retried at once keep 1.6.6's path (proposal solver-limits.md §4, Left)."""
    h1, h2 = T_7_1_LEVELS
    pair = beside(("A", network(T_7_1, h2, 2.0, 100.0, h1=h1)), ("F", SEARCHED["retry_hump"]()))
    project = with_plug(pair)
    real = solver_status.PumpTest
    kept_closed: list[float] = []

    def tested(old: Status, new: Status, gain: float, *rest: Any) -> Any:
        searching = "_first_running_point" in [f.f_code.co_name for f in _frames()]
        at_tie = old is new is Status.CLOSED and solver_status.at_closed_tie(gain, 19.7)
        if at_tie and not searching:  # the run's own tests, not its search's solves
            kept_closed.append(gain)
        return real(old, new, gain, *rest)

    monkeypatch.setattr(solver_status, "PumpTest", tested)
    alone, steps = bridged_pass(project)
    monkeypatch.undo()
    assert alone.converged, alone.message
    assert set(alone.closed_ties) == {"PUA"}  # re-opened by the closed tie's trigger ...
    assert len(kept_closed) >= 2  # ... after more than one test kept it closed there
    assert steps.unresolved == []
    first = first_run(project)
    assert not first.converged  # the premise: V8's singular step
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert (outcome.bridge_rerun, outcome.bridge_unresolved) == ("converged", ())
    state = solve_project(project)
    opened = solve_project(with_plug(pair, GATE_OPEN))
    assert state.converged, state.convergence.message
    assert opened.converged, opened.convergence.message
    same_within_d6(state, opened)
    assert {k: p.status for k, p in state.pump_results.items()} == {
        k: p.status for k, p in opened.pump_results.items()
    }
    root = first_stable_roots(T_7_1, H_R1 + (h2 - h1), (2.0, 100.0))[0]
    assert within_d6(state.pump_results["PUA"].operating_flow, root, FLOW_FLOOR)
    for key in ("V8:inlet", "V8:outlet", "P8:port_1"):
        assert within_d6(state.node_results[key].egl, 10.0, HEAD_FLOOR)


TYPED_TIES = {
    "below": (21.899, 41.599),
    "equal": (6.883, 26.583),
    "above": (13.629, 33.329),
}
"""t_7_1's levels typed elsewhere, R1 and R1 + 19.7 m to the millimetre (test inputs; the review of
the merge review's fixes, F2, its typed_ties.py with seed 7): as doubles R2 − R1 is 19.7 m less
3.6e-15 m, exactly 19.7 m, and 19.7 m + 3.6e-15 m, one ulp below, at and above the shutoff head
s² H₀(0) = 19.7 m, each within the closed tie's band."""

SPLIT_TIES = ((12.295, 31.995), (8.048, 27.748), (10.1, 29.8))
"""Typed ties one ulp above the shutoff head (the review's kernel_split.py) whose run beside the
plugged gate retries and searches the pump with SkylakeX's OpenBLAS kernels and closes it at the
tie for good (``test_a_typed_tie_never_ends_closed_at_its_tie_beside_a_plugged_gate``)."""

PLUG_PROBE = """
import ctypes, glob, json, os, sys
import scipy
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver.gga import BridgeSteps
from tests.unit.test_first_running_point import T_7_1, network, outer_loop
from tests.unit.test_ties_with_bridge_steps import with_plug
def core():
    where = os.path.join(os.path.dirname(scipy.__file__), os.pardir, "scipy.libs")
    for lib in glob.glob(os.path.join(where, "*openblas*")):
        name = getattr(ctypes.CDLL(lib), "scipy_openblas_get_corename", None)
        if name is not None:
            name.restype = ctypes.c_char_p
            return name().decode()
    return None
h1, h2 = json.loads(sys.argv[1])
project = with_plug(network(T_7_1, h2, 2.0, 100.0, h1=h1))
state = solve_project(project)
pump = state.pump_results.get("PU")
outcome = outer_loop(project)
first = outer_loop(project, bridges=BridgeSteps(take=False))
bridged = outer_loop(project, bridges=BridgeSteps(take=True))
print(json.dumps([core(), state.converged, state.convergence.message,
                  None if pump is None else pump.status,
                  None if pump is None else pump.operating_flow,
                  outcome.bridge_rerun, outcome.message == first.message,
                  bridged.converged, bridged.controls["PU"].status.value,
                  {pid: t.kind for pid, t in bridged.triggers.items()}, sorted(bridged.searches)]))
"""
"""Solves t_7_1 at the levels given beside ``with_plug``'s part in a process of its own, so that
OPENBLAS_CORETYPE chooses its kernels (``test_pump_above_shutoff.KERNEL_PROBE``): the solve's
convergence, message and PU's status and flow; its run again's outcome, and whether its message
is the first run's; and the run again's pass alone (``bridged_pass``): converged, PU's status, the
searches' triggers and the pumps searched."""


def on_every_kernel(levels: tuple[float, float]) -> dict[str | None, list[Any]]:
    """``PLUG_PROBE``'s report at ``levels`` with the default kernels and, where the processor has
    AVX2, OpenBLAS's Haswell kernels, by kernels (None: the default ones)."""
    reports: dict[str | None, list[Any]] = {}
    for kernels in (None, "Haswell") if avx2() else (None,):
        env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_CORETYPE"}
        if kernels is not None:
            env["OPENBLAS_CORETYPE"] = kernels
        api = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (env.get("PYTHONPATH"), api) if p)
        done = subprocess.run(
            [sys.executable, "-c", PLUG_PROBE, json.dumps(list(levels))],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        reports[kernels] = json.loads(done.stdout.strip().splitlines()[-1])
    return reports


def skip_without_haswell(reports: dict[str | None, list[Any]]) -> None:
    """After a test's assertions: skip where OpenBLAS's Haswell kernels did not run (no AVX2 here,
    or no OpenBLAS that says which core ran)."""
    if reports.get("Haswell", [None])[0] != "Haswell":
        pytest.skip(f"OpenBLAS's Haswell kernels did not run here: {reports}")


@pytest.mark.parametrize("side", sorted(TYPED_TIES))
def test_a_typed_tie_beside_a_plugged_gate_converges_whatever_the_kernels(side: str) -> None:
    """The review of the merge review's fixes, F2: which side of the shutoff head S the gain falls
    on at the pump's first closed test is set by the inputs' rounding and by the linear solve's
    last bits, which differ between OpenBLAS's kernels. Where its own rule re-opened the pump (the
    gain at or below S, retried and searched, T1) the fix kept its record, decided within
    round-off, and withdrew it only where the closed tie's trigger re-opened the pump from the
    test that made it (T3): of 200 random typed ties of t_7_1 beside a plugged gate, 67
    (SkylakeX's kernels) and 74 (Haswell's) stood, and every one at or below S failed on both
    (none stood on 00e71f8). Either way the closed tie is decided by the pump's search, and where
    the run ends with the pump running from its crossing the record is withdrawn: here, below, at
    and above S, the solve converges with PU at t_7_1's first stable root (brentq on its PCHIP and
    Colebrook) on every kernel, on its run again."""
    h1, h2 = TYPED_TIES[side]
    gain = h2 - h1
    assert abs(gain - 19.7) <= solver_status.closed_tie_band(19.7)  # the premise: a tie ...
    assert (gain > 19.7, gain == 19.7) == {"below": (False, False), "equal": (False, True)}.get(
        side, (True, False)
    )  # ... on the side named
    root = first_stable_roots(T_7_1, H_R1 + gain, (2.0, 100.0))[0]
    reports = on_every_kernel((h1, h2))
    for kernels, report in reports.items():
        core, converged, message, status, flow, rerun = report[:6]
        assert (converged, status, rerun) == (True, "running", "converged"), (kernels, message)
        assert within_d6(flow, root, FLOW_FLOOR), (kernels, core, flow, root)
    skip_without_haswell(reports)


@pytest.mark.parametrize("levels", SPLIT_TIES)
def test_a_typed_tie_never_ends_closed_at_its_tie_beside_a_plugged_gate(
    levels: tuple[float, float],
) -> None:
    """A guard of the withdrawal, and a kernel split it leaves (recorded in the proposal's §7): at
    these typed levels, one ulp above the shutoff head, SkylakeX's kernels solve PU:discharge one
    ulp below R2 at its first closed test in the run again (gain 19.699999999999996 m ≤ S), so its
    own rule re-opens it and it is retried and searched (T1); from the crossing its rule closes it
    by its head, its next closed test sees 19.700000000000003 m and keeps it closed, and the closed
    tie's trigger does not re-open a pump searched before in its run: the pass converges with PU
    closed at no flow, not the line's answer. That pass's record, its own rule at the tie, is
    kept (the pump did not end running from its crossing), and the first run's message stands
    ('unresolved'). With Haswell's kernels the first closed test sees 19.700000000000003 m, the
    trigger re-opens PU (T3), and the solve converges at the root. So, on every kernel: PU at
    t_7_1's first stable root (brentq), or the first run's message, never no flow at the tie.
    Measured: 7 of the 74 typed ties above S of the 200 split so (SkylakeX's kernels), none
    below or at S, and none with Haswell's."""
    h1, h2 = levels
    assert 0.0 < (h2 - h1) - 19.7 <= solver_status.closed_tie_band(19.7)  # the premise
    root = first_stable_roots(T_7_1, H_R1 + (h2 - h1), (2.0, 100.0))[0]
    reports = on_every_kernel(levels)
    for kernels, report in reports.items():
        core, converged, message, status, flow, rerun, first_stands = report[:7]
        bridged_converged, bridged_status, triggers, searched = report[7:]
        if converged:
            assert (status, rerun) == ("running", "converged"), (kernels, core)
            assert within_d6(flow, root, FLOW_FLOOR), (kernels, core, flow, root)
        else:
            assert (rerun, first_stands) == ("unresolved", True), (kernels, core, message)
            assert message.startswith(SINGULAR), (kernels, core, message)
            assert (bridged_converged, bridged_status) == (True, "closed"), (kernels, core)
            assert (triggers, searched) == ({"PU": "retry"}, ["PU"]), (kernels, core)
    skip_without_haswell(reports)


RHO_LIGHT, MU_LIGHT = 1.0, 1.0e-6
"""A custom fluid of 1 kg/m³ and 1e-6 Pa·s (test input; the schema's density is > 0): ν = 1e-6
m²/s, as water's, and 1e7 Pa(g) is a pressure head of about 1.02e6 m."""
P1 = 1.5e7
"""Pa(g): R1's and R3's surface pressure in ``high_tie``, a pressure head of 1,529,574.3 m."""
P2 = 15000294.199500002
"""Pa(g): R2's surface pressure in ``high_tie``, chosen so that its head, as the build forms it
(elevation + level + p/(ρ g)), lies 2⁻³² m (one ulp there, 2.33e-10 m) above R1's + 30 m."""


def high_tie() -> Project:
    """The two-maxima line (shutoff head 30 m) on 2 m + 2 m pipes between R1 and R2, both 2 m
    levels under surface pressures of 1.5e7 Pa(g) and P2 in RHO_LIGHT, so that the head across PU
    closed is 30 m + 2.33e-10 m, within the closed tie's band (1e-9 m), at EGLs of about 1.53e6 m;
    beside ``with_plug``'s part (R3 at P1 too)."""
    project = make_project(
        "high-tie",
        "A closed tie at heads of 1.5e6 m (test input)",
        custom_fluid("Light liquid (custom input)", RHO_LIGHT, MU_LIGHT),
        [
            reservoir("R1", 0.0, 2.0, surface_pressure=P1, nominal_size=D),
            pump_component("PU", 0.0, "C1", nominal_size=D),
            reservoir("R2", 0.0, 2.0, surface_pressure=P2, nominal_size=D),
            reservoir("R3", 0.0, 10.0, surface_pressure=P1, nominal_size=D),
            gate("V8", GATE_NEARLY_CLOSED),
            plug("P8", 0.0, nominal_size=D),
        ],
        [
            pipe("L1", "R1:port_1", "PU:suction", 2.0),
            pipe("L2", "PU:discharge", "R2:port_1", 2.0),
            pipe("L8", "R3:port_1", "V8:inlet"),
            pipe("L9", "V8:outlet", "P8:port_1"),
        ],
        pump_library=[pump_curve("C1", TWO_MAXIMA)],
    )
    return project


def test_a_closed_tie_whose_heads_round_off_reaches_past_its_band_is_still_unresolved() -> None:
    """A guard of finding 1's rule: the closed tie decides the pump only where the heads can tell
    the band's edge. At EGLs of 1.53e6 m, r = 4ε × 1,529,604 m = 1.36e-9 m, larger than the band's
    margin above the head across PU closed (1e-9 − 2.33e-10 m): with its discharge head moved up
    by r, the head across it lies outside the band and its rule, the tie decided, keeps it closed.
    So its re-opening is decided within round-off, it is recorded, and the first run's message
    stands (it passes on the merged code too, which read the pump's own rule)."""
    h1 = (0.0 + 2.0) + P1 / (RHO_LIGHT * g)  # as the build forms a reservoir's head
    h2 = (0.0 + 2.0) + P2 / (RHO_LIGHT * g)
    shutoff = 30.0
    band = solver_status.closed_tie_band(shutoff)
    above = (h2 - h1) - shutoff
    assert 0.0 < above <= band  # the premise: a closed tie ...
    r = ENERGY_ROUNDOFF * max(abs(h1), abs(h2))
    assert r > band - above  # ... whose heads' round-off reaches past the band's edge
    assert (h2 + r) - h1 - shutoff > band
    project = high_tie()
    alone, steps = bridged_pass(project)
    assert alone.converged, alone.message
    assert set(alone.closed_ties) == {"PU"}  # re-opened at the closed tie (T3)
    [rule] = steps.unresolved
    assert (rule.element_id, rule.kind) == ("PU", "pump")
    assert rule.roundoff == pytest.approx(r, rel=1e-12)
    first = first_run(project)
    assert not first.converged
    outcome = outer_loop(project)
    assert not outcome.converged
    assert outcome.bridge_rerun == "unresolved"
    assert [u.element_id for u in outcome.bridge_unresolved] == ["PU"]
    assert outcome.message == first.message


def far_deadhead(cv: float) -> Project:
    """The merge review's far_deadhead.py: R1 (2 m) → L1 → V9 (a gate at Cv ``cv``) → L2 → the
    ideal tee T1, whose run feeds AF1 (0.01 m³/s out) through L3 and whose branch runs through L4,
    the two-maxima pump PU and L5 to a plug PL: PU dead-headed beyond V9, at EGLs of about
    −c Q² = −1.77e16 m at Cv 1e-6."""
    return make_project(
        "far-dead",
        "A dead-headed pump beyond a nearly closed gate (test input)",
        custom_fluid(FLUID_NAME, RHO, MU),
        [
            reservoir("R1", 0.0, H_R1, nominal_size=D),
            gate("V9", cv),
            ideal_tee("T1", 0.0, nominal_size=D),
            assigned_flow("AF1", 0.0, 0.01, nominal_size=D),
            pump_component("PU", 0.0, "C1", nominal_size=D),
            plug("PL", 0.0, nominal_size=D),
        ],
        [
            pipe("L1", "R1:port_1", "V9:inlet"),
            pipe("L2", "V9:outlet", "T1:run_inlet"),
            pipe("L3", "T1:run_outlet", "AF1:port_1"),
            pipe("L4", "T1:branch", "PU:suction"),
            pipe("L5", "PU:discharge", "PL:port_1"),
        ],
        pump_library=[pump_curve("C1", TWO_MAXIMA)],
    )


def test_a_pump_whose_own_rule_is_decided_within_round_off_in_the_final_pass_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A guard of findings 1 and 2: an open pump, at no closed tie, whose own rule in the run's
    final pass is decided within round-off is still recorded, beside a search whose own solves'
    records are dropped. far_deadhead at Cv 1e-6: PU, open at zero flow and dead-headed before
    its plug, has 30 m across it at EGLs of −1.77e16 m, where r is 15.7 m: its rule (OPEN →
    CLOSED if EGL_d − EGL_s > s² H₀(0) + Htol) closes it with its discharge head moved up by r.
    Its search (T2, converged open at zero flow) ran in the run again and found no head. Neither
    the run again's answer nor its reason stands (passes on the merged code too)."""
    project = far_deadhead(GATE_NEARLY_CLOSED)
    watch = Searches(monkeypatch)
    alone, steps = bridged_pass(project)
    assert alone.converged, alone.message
    assert not alone.closed_ties  # no closed tie
    assert alone.controls["PU"].status is Status.OPEN
    assert {pid: miss.reason for pid, miss in alone.missed.items()} == {"PU": "no_head"}
    assert watch.calls  # a search ran, and its solves at fixed flows took no part in the record
    [rule] = steps.unresolved
    assert (rule.element_id, rule.kind) == ("PU", "pump")
    assert rule.roundoff > 15.0
    first = first_run(project)
    outcome = outer_loop(project)
    assert not outcome.converged
    assert outcome.bridge_rerun == "unresolved"
    assert [u.element_id for u in outcome.bridge_unresolved] == ["PU"]
    assert outcome.message == first.message


RL_110 = tuple(zip((0.0, 0.01, 0.02, 0.03, 0.04), CLOSED_TIES["rl_110"][0], strict=True))
"""The 1.6.6 review's rl_110 curve at speed 1 (``test_first_running_point.CLOSED_TIES``)."""

EXACT_TIES = {
    "retry_two_maxima_s0.8": (
        lambda: SEARCHED["retry_two_maxima_s0.8"](),
        TWO_MAXIMA,
        (50.0, 100.0),
    ),
    "rl_110": (
        lambda: network(RL_110, H_R1 + CLOSED_TIE_SPEED**2 * 30.0, 2.0, 2.0, speed=0.8),
        RL_110,
        (2.0, 2.0),
    ),
}
"""Lines at the exact tie, R2 at H_R1 + 0.8 × 0.8 × 30 m, whose static rise is the shutoff head as
the solver computes it, 19.200000000000003 m: the network, its curve at speed 1 and its pipes'
lengths, the pump at speed 0.8. The two-maxima line on 50 m + 100 m pipes
(``test_first_running_point.SEARCHED``) and the 1.6.6 review's rl_110 on 2 m + 2 m
(tie_plus_plug.py's third line)."""


def recording(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, float, Any, bool]]:
    """Every record the round-off check makes in a run taking bridge steps (``_note_unresolved``):
    the element, the head difference its rule read (h1 − h2), the rule, and whether it was made as
    a closed tie's (``gga.BridgeSteps.at_tie``). Not those a held pump's closed trial makes in the
    record of its own (method 1.6.8), which must leave the run's as it was."""
    real, trial = solver_status._note_unresolved, solver_status._closed_state_holds
    made: list[tuple[str, float, Any, bool]] = []
    of_trials: list[Any] = []

    def noted(bridges: Any, control: Any, h1: float, h2: float, rule: Any, *rest: Any) -> Any:
        before = len(bridges.unresolved) if bridges is not None else 0
        record = real(bridges, control, h1, h2, rule, *rest)
        if bridges is not None and len(bridges.unresolved) > before:
            at_tie = control.component_id in getattr(bridges, "at_tie", ())
            if not of_trials:
                made.append((control.component_id, h1 - h2, rule, at_tie))
        return record

    def tried(*args: Any, **kwargs: Any) -> Any:
        run = kwargs["bridges"]
        before = list(run.unresolved), set(run.at_tie)
        of_trials.append(run)
        try:
            return trial(*args, **kwargs)
        finally:
            of_trials.pop()
            assert (run.unresolved, run.at_tie) == before

    monkeypatch.setattr(solver_status, "_closed_state_holds", tried)
    monkeypatch.setattr(solver_status, "_note_unresolved", noted)
    return made


@pytest.mark.parametrize("name", sorted(EXACT_TIES))
def test_an_exact_tie_decided_by_its_search_converges_on_its_run_again(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The prover's P1 and the review of the merge review's fixes, F2, at an exact tie: a closed
    rising pump whose own rule re-opens it with the head across it equal to its shutoff head
    (CLOSED → OPEN if EGL_d − EGL_s ≤ s² H₀(0)), and with that head one ulp higher would keep it
    closed. Its decision rests on round-off, r = 4ε × 21.2 m, about 1.9e-14 m, but within the
    closed tie's band (1e-9 m) either way: re-opened, it is retried and searched (T1); kept
    closed, the closed tie's trigger re-opens it at a convergence and searches it (T3). Its rule
    with the tie decided, CLOSED only above s² H₀(0) + band, is not decided within r there, so the
    record is made as a closed tie's, and withdrawn where the run converges with the pump running
    from the crossing its search found, as here: both lines run again with bridge steps beside a
    plugged gate and stand. As built by the merge review's fixes such a record stood, and so did
    the first run's singular message (this test replaces
    ``test_an_exact_tie_decided_by_the_pumps_own_rule_is_still_recorded``, which asserted that:
    every premise it asserted is asserted here, and the outcome it pinned is now asserted to be
    the line's own answer).

    Expected: each line alone, an independent solve with no singular step (every EGL and flow
    within D6), and its first stable root by brentq on its PCHIP at speed 0.8 and Colebrook."""
    build, points, lengths = EXACT_TIES[name]
    project = with_plug(build())
    made = recording(monkeypatch)
    alone, steps = bridged_pass(project)
    assert alone.converged, alone.message
    assert not alone.closed_ties
    assert alone.triggers["PU"].kind == "retry"
    [(pump_id, gain, rule, at_tie)] = made
    shutoff = CLOSED_TIE_SPEED**2 * 30.0
    assert (pump_id, gain) == ("PU", shutoff)  # the exact tie, as the solver computes it
    assert rule.func is solver_status._fixed_speed_rule  # its own rule, decided within r
    assert at_tie  # within the closed tie's band whichever way it went
    assert "PU" in alone.searches  # the crossing its search found ...
    assert alone.controls["PU"].status is Status.OPEN  # ... from which it runs
    assert steps.unresolved == []  # so the record is withdrawn
    monkeypatch.undo()
    assert not first_run(project).converged  # the premise: V8's singular step
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert (outcome.bridge_rerun, outcome.bridge_unresolved) == ("converged", ())
    state = solve_project(project)
    line = solve_project(build())
    assert state.converged, state.convergence.message
    assert line.converged, line.convergence.message
    same_within_d6(state, line)
    assert state.pump_results["PU"].status == line.pump_results["PU"].status == "running"
    root = first_stable_roots(scaled(points, CLOSED_TIE_SPEED), H_R1 + shutoff, lengths)[0]
    assert within_d6(state.pump_results["PU"].operating_flow, root, FLOW_FLOOR)
    for key in ("V8:inlet", "V8:outlet", "P8:port_1"):
        assert within_d6(state.node_results[key].egl, 10.0, HEAD_FLOOR)


def test_an_exact_tie_that_a_hold_decides_is_still_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A guard of the closed tie's withdrawal (the prover's P2): only a pump that runs from the
    crossing its search found is withdrawn. The drooping curve (30, 31, 28, 20 m at 0 to 0.03 m³/s)
    at an exact tie, R2 at H_R1 + 30 m, on 10 m + 20 m pipes, beside a plugged gate (the prover's
    repro_exact_tie.py): in the run again PU, closed at its convergence check with 0.736 m above
    its shutoff head across it, is tested closed with exactly 30 m across it and its own rule
    re-opens it, a decision within round-off (r = 4ε × 32 m, 2.84e-14 m) and within the closed
    tie's band, recorded as a closed tie's; but no search decides it: the cycle that follows is
    a hold (1.6.6), and it ends held above its shutoff head. Kept closed, the closed tie's trigger
    would have searched it, and a hold can end on a later root than the search's crossing (the
    proposal's A-4), so the record stands, and with it the first run's message (it passes on the
    merge review's fixes too). The bridged pass alone ends within D6 of the line alone, the answer
    this guard throws away (the proposal's §7, Later)."""
    line = PumpLine(DROOPING, H_R1 + 30.0, l1=10.0, l2=20.0).project()
    project = with_plug(line)
    made = recording(monkeypatch)
    alone, steps = bridged_pass(project)
    monkeypatch.undo()
    assert alone.converged, alone.message
    assert set(alone.held_pumps) == {"PU"}
    assert not alone.searches
    assert not alone.closed_ties
    [(pump_id, gain, rule, _)] = made
    assert (pump_id, gain) == ("PU", 30.0)  # the exact tie
    assert rule.func is solver_status._fixed_speed_rule
    [record] = steps.unresolved
    assert (record.element_id, record.kind) == ("PU", "pump")
    assert record.roundoff == pytest.approx(ENERGY_ROUNDOFF * (H_R1 + 30.0), rel=1e-12)
    by_itself = outer_loop(line)
    assert by_itself.converged, by_itself.message
    assert within_d6(
        float(alone.gga.flows[alone.controls["PU"].link]),
        float(by_itself.gga.flows[by_itself.controls["PU"].link]),
        FLOW_FLOOR,
    )
    first = first_run(project)
    outcome = outer_loop(project)
    assert not outcome.converged
    assert outcome.bridge_rerun == "unresolved"
    assert [u.element_id for u in outcome.bridge_unresolved] == ["PU"]
    assert outcome.message == first.message


# --------------------------------------------------------------------------- finding 2


def forced_records(check: bool = True) -> Project:
    """The merge review's forced_records.py: R1 (2 m) → L1 → V9 (a gate at Cv 1e-6) → L2 → CV (a
    check valve, cracking at 0 Pa) → L2b → PU (two-maxima) → L3 → R2 at the tie (32 m), beside
    ``with_plug``'s part, which makes the first run end on a singular step; ``check`` False leaves
    CV out (L2 to PU). With PU's flow fixed in its search's solves V9 is a dangling bridge and the
    EGLs beyond it about −1.1e15 m, where CV's rule is decided within their round-off; in the
    answer PU carries a flow of order 1e-15 m³/s and CV's heads are 2 m."""
    components = [
        reservoir("R1", 0.0, H_R1, nominal_size=D),
        gate("V9", GATE_NEARLY_CLOSED),
        pump_component("PU", 0.0, "C1", nominal_size=D),
        reservoir("R2", 0.0, TIE, nominal_size=D),
    ]
    if check:
        components.append(check_valve("CV", 0.0, "check", nominal_size=D))
        connections = [
            pipe("L1", "R1:port_1", "V9:inlet"),
            pipe("L2", "V9:outlet", "CV:inlet"),
            pipe("L2b", "CV:outlet", "PU:suction"),
            pipe("L3", "PU:discharge", "R2:port_1"),
        ]
    else:
        connections = [
            pipe("L1", "R1:port_1", "V9:inlet"),
            pipe("L2", "V9:outlet", "PU:suction"),
            pipe("L3", "PU:discharge", "R2:port_1"),
        ]
    return with_plug(
        make_project(
            "forced-records",
            "A search's solves meet the round-off record (test input)",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[pump_curve("C1", TWO_MAXIMA)],
        )
    )


def gate_root() -> float:
    """PU's first stable root in ``forced_records``, closed form: m(Q) = H(Q) − (32 − 2) m −
    c Q|Q| − h_pipes(Q), H the two-maxima curve's PCHIP (SciPy), c = K/(2 g A²) of V9 with K from
    fluids' Cv_to_K (D9), h_pipes = 128 μ L Q/(π ρ g D⁴) over the 40 m of 0.1 m pipe
    (Hagen–Poiseuille: laminar at such flows, Re far below 2000), CV's loss at these flows below
    1e-30 m. On the curve's first piece H(Q) = H(0) + a₁ Q + a₂ Q² + a₃ Q³ (the PCHIP's own
    coefficients), and H(0) = 30 m = 32 − 2 m (the tie), so m(Q)/Q = a₁ − 128 μ L/(π ρ g D⁴) +
    (a₂ − c) Q + a₃ Q², whose root, solved where H(Q) − H(0) is not lost in the doubles of
    30 m, is near a₁/c (a₁ = H'(0) = 250 m per m³/s): about 1.4e-18 m³/s, m > 0 below it."""
    flows, heads = zip(*TWO_MAXIMA, strict=True)
    curve = PchipInterpolator(flows, heads)
    a3, a2, a1, a0 = (float(x) for x in curve.c[:, 0])  # the first piece, powers of Q
    assert a0 == TIE - H_R1  # the premise: the tie
    area = math.pi * D * D / 4.0
    c = float(fluids.fittings.Cv_to_K(GATE_NEARLY_CLOSED, D)) / (2.0 * g * area * area)
    laminar = 128.0 * MU * 40.0 / (math.pi * RHO * g * D**4)

    def m_over_q(q: float) -> float:
        return a1 - laminar + (a2 - c) * q + a3 * q * q

    guess = a1 / c
    assert m_over_q(guess / 10.0) > 0.0 > m_over_q(guess * 10.0)
    return float(brentq(m_over_q, guess / 10.0, guess * 10.0, xtol=1.0e-30))


def test_a_searchs_solves_at_fixed_flows_leave_only_their_counts_in_the_run_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 2 (forced_records.py): the search's solves at fixed flows solve hypothetical states,
    PU's flow fixed, which the answer does not rest on: the run goes on from the crossing's flows
    (or, with none found, where it was) and every rule is applied again to its own solves. As
    merged they shared the run's record, and CV's rule, decided within round-off at the EGLs of
    −1.1e15 m that PU's fixed flow puts beyond V9, kept the converged run again from standing
    ('unresolved'), though the run again alone converges with or without the search. Now the
    search's solves keep a record of their own and add only its counts to the run's: the run again
    converges and stands, PU at its first stable root within D6 (the closed form, ``gate_root``;
    measured 8.7e-15 m³/s against 1.4e-18, both well inside the 1e-9 m³/s floor), its heads R1's
    and R2's, and the methods item counts every bridge step taken, the search's included."""
    project = forced_records()
    first = first_run(project)
    assert not first.converged
    assert first.message.startswith(SINGULAR)  # V8's singular step
    real = solver_gga.bridge_step
    taken = {"run": 0, "search": 0}

    def counted(*args: Any, **kwargs: Any) -> Any:
        step = real(*args, **kwargs)
        frames = [f.f_code.co_name for f in _frames()]
        if step is not None and "_bridge_rerun" in frames:  # every one is taken there
            taken["search" if "_first_running_point" in frames else "run"] += 1
        return step

    monkeypatch.setattr(solver_gga, "bridge_step", counted)
    outcome = outer_loop(project)
    assert outcome.converged, outcome.message
    assert (outcome.bridge_rerun, outcome.bridge_unresolved) == ("converged", ())
    assert {pid: miss.reason for pid, miss in outcome.missed.items()} == {"PU": "halvings"}
    assert taken["search"] > 0  # the premise: the search's solves took bridge steps
    assert outcome.bridge_steps == taken["run"] + taken["search"]
    taken.update(run=0, search=0)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    assert f"run again taking bridge steps ({sum(taken.values())} taken), it converged" in (
        bridge_item(state)
    )
    pump = state.pump_results["PU"]
    assert within_d6(pump.operating_flow, gate_root(), FLOW_FLOOR)
    assert within_d6(state.node_results["PU:suction"].egl, H_R1, HEAD_FLOOR)
    assert within_d6(state.node_results["PU:discharge"].egl, TIE, HEAD_FLOOR)
    assert within_d6(state.valve_results["CV"].flow, gate_root(), FLOW_FLOOR)
    monkeypatch.undo()
    without = solve_project(forced_records(check=False))  # the same line without CV
    assert without.converged, without.convergence.message
    assert within_d6(pump.operating_flow, without.pump_results["PU"].operating_flow, FLOW_FLOOR)


# --------------------------------------------------------------------------- the counts' words


def test_the_words_count_every_run_of_the_loop_a_solve_makes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The merge review's nit: where a run replaced by the chain (slice A: the run from a crossing,
    replaced by 1.6.6's) and a run again with bridge steps both occur, the counts include every run
    of the loop the solve made, up to three in each pass, and the words said 'both runs'. Built so:
    the hump line at 31.95 m (retried and searched, T1) beside a plugged gate, its crossing's
    flows given a reverse flow through PU as in ``test_first_running_point``'s replaced-run test,
    so that in the run again the run from the crossing does not converge and 1.6.6's loop is run
    again: one first run (it ends on V8's singular step before any search: its inner solves never
    converge), then two taking bridge steps. Both the slice A item and the bridge item now say
    all three are counted, and how many of each. A first run that searches and then ends on a
    singular step was not constructed (the proposal's §10 says why)."""
    project = with_plug(SEARCHED["retry_hump"]())

    def reverse(built: Any, pump_id: str, **kwargs: Any) -> Any:
        found, spent = watch.real_search(built, pump_id, **kwargs)
        if not isinstance(found, solver_status.FirstRunningPoint):
            return found, spent
        flows = found.flows.copy()
        flows[built.pumps[pump_id].link_index] = -0.05
        return solver_status.FirstRunningPoint(
            found.flow, flows, found.bracket, found.solves
        ), spent

    watch = Searches(monkeypatch, reverse)
    real = solver_status._outer_loop
    runs: list[solver_status.OuterLoopResult] = []

    def watched(built: Any, **kwargs: Any) -> solver_status.OuterLoopResult:
        outcome = real(built, **kwargs)
        if not watch.depth:
            runs.append(outcome)
        return outcome

    monkeypatch.setattr(solver_status, "_outer_loop", watched)
    state = solve_project(project)
    assert state.converged, state.convergence.message
    first, replaced, kept = runs  # the premise: one first run, two run again
    assert not first.converged
    assert not replaced.converged
    assert kept.converged
    assert replaced.searches
    assert not first.searches
    assert (state.convergence.inner_iterations, state.convergence.outer_iterations) == (
        kept.inner_iterations,
        kept.outer_iterations,
    )
    counted = "all 3 runs of the loop (1 first, 2 run again taking bridge steps)"
    assert bridge_item(state).endswith(
        f"it converged, and that answer stands, the Newton and outer iterations of {counted} "
        "counted."
    )
    [item] = [i for i in pumps_section(state).items if i.startswith("The solve from the first")]
    assert f"and that answer stands; the Newton iterations of {counted} are counted (" in item
    assert "both runs" not in item + bridge_item(state)


def test_the_runs_counted_are_named_with_how_many() -> None:
    """``methods.runs_counted``, every branch (the merge review's nit; CLAUDE.md D10): two runs of
    the loop counted read 'both runs', with a run again among them or none; more name how many,
    and how many of each where any was run again taking bridge steps. Three runs with none run
    again is slice A's whole chain in one pass (the run from a crossing replaced by 1.6.6's, and
    that by 1.6.5's), whose Pumps item names them so; four or more need a run again too, up to
    three in each pass."""
    h1, h2 = T_7_1_LEVELS
    outcome = outer_loop(network(T_7_1, h2, 2.0, 100.0, h1=h1))
    assert (outcome.runs, outcome.rerun_runs) == (1, 0)  # the premise: one run, as solved

    def words(runs: int, again: int) -> str:
        return runs_counted(dataclasses.replace(outcome, runs=runs, rerun_runs=again))

    assert words(2, 0) == "both runs"
    assert words(2, 1) == "both runs"
    assert words(3, 0) == "all 3 runs of the loop"
    assert words(3, 1) == "all 3 runs of the loop (2 first, 1 run again taking bridge steps)"
    assert words(3, 2) == "all 3 runs of the loop (1 first, 2 run again taking bridge steps)"
    assert words(6, 3) == "all 6 runs of the loop (3 first, 3 run again taking bridge steps)"


# --------------------------------------------------------------------------- the round-off check


def test_the_closed_ties_rule_is_checked_with_the_tie_decided() -> None:
    """The rule the round-off check reads for a closed pump at the closed tie (finding 1): its own
    rule, CLOSED → OPEN if EGL_d − EGL_s ≤ s² H₀(0), re-opened where the head across it lies within
    the closed tie's band (``status.at_closed_tie``), as ``_update_controls`` decides it for a pump
    in 'tied'. It is OPEN up to s² H₀(0) + band and CLOSED above, so the check records it only
    where a head moved by r carries the gain across s² H₀(0) + band: t_7_1's typed tie (one ulp
    above 19.7 m, r = 2.26e-14 m) is not recorded, its own rule is; at heads of 1e6 m (r =
    8.9e-10 m) a gain 9e-10 m above the shutoff head is, and a gain beyond the band is decided by
    its own rule, CLOSED."""
    shutoff = 19.7
    own = functools.partial(solver_status._fixed_speed_rule, Status.CLOSED, 0.0, shutoff, None)
    tied = functools.partial(solver_status._closed_tie_rule, own, shutoff)
    h1, h2 = T_7_1_LEVELS
    r = ENERGY_ROUNDOFF * max(abs(h1), abs(h2))
    moved = ((h2 - r, h1), (h2 + r, h1), (h2, h1 - r), (h2, h1 + r))
    assert own(h2, h1) is Status.CLOSED
    assert any(own(a, b) is Status.OPEN for a, b in moved)  # its own rule: within round-off
    assert tied(h2, h1) is Status.OPEN
    assert all(tied(a, b) is Status.OPEN for a, b in moved)  # with the tie decided: not
    assert solver_status._decided_within_roundoff(h2, h1, own) == pytest.approx(r, rel=1e-12)
    assert solver_status._decided_within_roundoff(h2, h1, tied) is None
    band = solver_status.closed_tie_band(shutoff)
    big = 1.0e6
    near = big + shutoff + 0.9 * band  # inside the band, within r of its edge
    assert 0.0 < (near - big) - shutoff <= band
    assert ENERGY_ROUNDOFF * near > band - ((near - big) - shutoff)
    assert tied(near, big) is Status.OPEN
    assert solver_status._decided_within_roundoff(near, big, tied) == pytest.approx(
        ENERGY_ROUNDOFF * near, rel=1e-12
    )
    beyond = big + shutoff + 3.0 * band
    assert tied(beyond, big) is own(beyond, big) is Status.CLOSED
