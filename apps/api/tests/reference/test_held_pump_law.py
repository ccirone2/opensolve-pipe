"""The reference law for a fixed-speed pump held running (loose ends C, item II; CLAUDE.md D6,
D8 and D9 as decided for METHOD_VERSION 1.6.5).

Written by a tester who did not read ``services/``; nothing here computes an expected value with
solver code. ``element_laws.pump_state_problem`` and ``network_check.state_problems`` check that a
reported pump status is the one the status rule selects at the reported flows and EGLs. Up to
1.6.4 that rule was EPANET 2.2's pumpstatus on the EGL (TSD §5.4), S = s²H₀(0): running needs
Q > 0 and a lift EGL_d − EGL_s ≤ S − margin, no_flow needs Q = 0 and a lift ≥ S + margin (margin
−Htol: the rule within its head tolerance, Htol 10⁻⁴ m). 1.6.5 holds a fixed-speed pump running
where that rule has no consistent state (open, the rule closes it; closed, some rule moves), as
long as its head stays within s²H₀,max + Htol, the curve's highest head at its speed. The law
now accepts a running pump whose lift fails the running test **only when it can show that**:

- the pump lies in the band 1.6.5 may hold it in (``element_laws.in_held_band``): Q > 0,
  lift − S ≥ margin and s²H₀,max − lift ≥ margin, s²H₀,max = s² max(H₀(0), max hᵢ), the largest
  value of the law over [0, s × the last point] (``element_laws.highest_head``; the end tangent
  beyond the last point is not taken);
- and its closed state, the pump at no flow with every other element in its reported state, is
  shown not to hold (``element_laws.closed_state_changes``), against a tolerance |margin| in the
  closed state's favour: its own rule re-opens it, S − lift_closed > |margin| (its own no_flow
  test fails at margin −|margin|), or another element's own rule moves it from its reported
  status there: its EPANET 2.2 transition (``network_check.element_status_move``), every
  inequality that moves it clear by |margin|. An element whose state holds beside another does
  not move: a check valve left open at zero flow with no head across it stays open (cvstatus,
  hydstatus.c:197-200), though it is not *clearly* open (``valve_state_problem``).
  ``network_check.closed_alternative`` solves that closed state on the suite's own laws
  (``solve_network``, SciPy's fsolve, from the reported answer); a caller may give it instead.

Every other case is exactly as strict as before: a running pump above its highest point, one
whose closed state holds (CS-2's band, with or without a discharge check valve), one with no
closed state given or solvable, one within |margin| of a threshold, one with no forward flow,
an 'off' pump and every speed-controlled pump
(CLAUDE.md D11: never held; ``controlled_pump_state_problem`` is unchanged) are flagged as they
were. A closed lift within Htol of S shows nothing: there the no_flow test itself accepts the
closed state, so a static rise equal to the shutoff head (R2 32.0 m on the PumpLine, which 1.6.5
holds because EPANET 2.2 re-opens a closed pump at a head of at most S) cannot be shown
inconsistent within the rule's tolerance and stays flagged.

Inputs and expected values (D8): every curve point, level, length, bore and roughness is a test
input; the liquid is the suite's test liquid A (998 kg/m³, 1 mPa·s). Pump heads are SciPy's
``PchipInterpolator`` through the points (``element_laws.pump_head``); pipe losses are
Darcy–Weisbach with f from ``fluids.friction.Colebrook`` (``line.Line``); the check valve's K is
``fluids.fittings.K_swing_check_valve_Crane`` (``element_laws.valve_k``); every root is a
``brentq`` on those laws (``derivations_running_point`` for the PumpLine, ``TeeLine`` and
``CheckValveLine`` below). At zero flow no pipe loses anything and an open check valve with no
cracking pressure has no head across it, so a closed pump's lift on the PumpLine and the
CheckValveLine is the static rise h2 − H_R1. The two API tests check the solver's reported
answers against the law, and the CheckValveLine's against D6 and the status rules, nothing else.
"""

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.optimize import brentq

from opensolve_pipe.main import app
from opensolve_pipe.models.components import CheckValve, Component, ControlValve, Pump
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.solver import solve_project
from tests.reference import derivations as dv
from tests.reference import derivations_messages_a2 as dm
from tests.reference import derivations_running_point as rp
from tests.reference import element_laws as el
from tests.reference import network_check as nc
from tests.reference.case_format import (
    check_valve,
    control_valve,
    custom_fluid,
    flow_control,
    ideal_tee,
    make_project,
    pump,
    reservoir,
)
from tests.reference.free_levels import free_level_problems
from tests.reference.line import Line

HTOL = el.HTOL
MARGINS = [pytest.param(-HTOL, id="rule"), pytest.param(el.STATE_MARGIN, id="state-margin")]
CURVE = dm.curve(dm.DROOPING)
"""CS-2's drooping curve 30/31/28/20 m at 0/0.01/0.02/0.03 m³/s (a test input)."""
S, TOP = 30.0, 31.0
"""m: its shutoff head and its highest point at s = 1 (asserted against the law)."""
Q = 0.0125
"""m³/s: a forward flow for the rule-only checks, which read the flow's sign alone."""

HELD = [
    pytest.param("drooping", rp.SHUTOFF_LESS_HALF, id="drooping-31.5"),
    pytest.param("drooping", 31.0, id="drooping-31.0"),
    *(
        pytest.param(shape, rp.SHUTOFF_LESS_HALF, id=f"{shape}-31.5")
        for shape in ("flat_top", "rise_level", "rising", "two_maxima")
    ),
]
"""PumpLine points 1.6.5 holds and the law can show: the static rise at least 0.5 m below the
shutoff head, one stable forward root above it and within the highest point
(``derivations_running_point.rule_ii_point``)."""


def pump_line_answer(
    pl: dm.PumpLine, q: float
) -> tuple[Project, dict[str, float], dict[str, float]]:
    """The project, flows and port EGLs of the PumpLine carrying q (``rp.port_heads``)."""
    return pl.project(), {"L1": q, "L2": q}, rp.port_heads(pl, q)


def problems(
    pl: dm.PumpLine, q: float, state: str, margin: float, *, closed: el.ClosedAlternative | None
) -> list[str]:
    project, flows, egl = pump_line_answer(pl, q)
    given = {} if closed is None else {"PU": closed}
    return nc.state_problems(project, flows, egl, {"PU": state}, margin, closed=given)


# --------------------------------------------------------------------------- the highest head

HIGHEST_CURVES: dict[str, rp.Points] = {
    **rp.SHAPES,
    "falling": dm.FALLING,
    "late_start_rising": ((0.005, 30.5), (0.01, 31.0), (0.02, 28.0)),
    "late_start_falling": ((0.005, 30.0), (0.01, 29.0), (0.02, 25.0)),
}
"""Curves (m³/s, m; test inputs): item II's shapes, a falling curve, and two whose first point
lies at Q > 0, where H₀(0) is the start tangent's value (below the first point's head on the
rising one, above every data head on the falling one)."""


@pytest.mark.parametrize("speed", [1.0, 0.9])
@pytest.mark.parametrize("name", list(HIGHEST_CURVES))
def test_the_highest_head_is_the_laws_largest_value(name: str, speed: float) -> None:
    """``highest_head`` = s² max(H₀(0), max hᵢ) is the largest value of the suite's law
    s²H₀(Q/s) over [0, s × the last point], sampled at 30,001 flows (which include Q = 0 and
    every data point's s·Qᵢ; one fit, ``element_laws.head_fit``, the PCHIP ``pump_head``
    evaluates), and it is the law's value at Q = 0 or at a data point."""
    points = HIGHEST_CURVES[name]
    curve = dm.curve(points)
    top = el.highest_head(curve, speed)
    fit = el.head_fit(curve)
    flows = np.linspace(0.0, speed * points[-1][0], 30001)
    sampled = max(speed * speed * fit.value(float(q) / speed) for q in flows)
    assert sampled <= top * (1.0 + 1.0e-12)
    assert sampled == pytest.approx(top, abs=1.0e-9)
    at_points = [el.pump_head(curve, speed, speed * q) for q, _ in points]
    assert top == pytest.approx(max(el.shutoff_head(curve, speed), *at_points), rel=1.0e-15)
    if name == "late_start_falling":
        assert top == el.shutoff_head(curve, speed) > speed * speed * 30.0  # no band to hold in


def test_the_drooping_curves_thresholds() -> None:
    """S and s²H₀,max of CS-2's curve, which the rule-only checks below use."""
    assert el.shutoff_head(CURVE, 1.0) == S
    assert el.highest_head(CURVE, 1.0) == TOP


# --------------------------------------------------------------------------- the rule's bounds

REOPENS = el.ClosedAlternative(29.5)
"""A closed state whose own rule re-opens the pump: lift 0.5 m below S."""
HOLDS = el.ClosedAlternative(30.3)
"""A closed state that holds: lift 0.3 m above S (CS-2's band), no other element moves."""
OTHER_MOVES = el.ClosedAlternative(30.3, ("CV: its rule moves it from open to closed",))
"""A closed state PU's own rule keeps (lift 30.3 m) in which another element's rule moves it."""


@pytest.mark.parametrize(
    ("lift", "closed", "accepted"),
    [
        pytest.param(S + 0.5 * HTOL, None, True, id="within-S+Htol-as-before"),
        pytest.param(S + 2.0 * HTOL, None, False, id="above-S+Htol-no-closed-state"),
        pytest.param(S + 2.0 * HTOL, REOPENS, True, id="held-just-above-S+Htol"),
        pytest.param(30.5, REOPENS, True, id="held"),
        pytest.param(TOP + 0.5 * HTOL, REOPENS, True, id="held-up-to-top+Htol"),
        pytest.param(TOP + 2.0 * HTOL, REOPENS, False, id="above-top+Htol"),
        pytest.param(33.0, REOPENS, False, id="far-above-top"),
        pytest.param(30.5, HOLDS, False, id="closed-state-holds"),
        pytest.param(30.5, el.ClosedAlternative(S - 2.0 * HTOL), True, id="reopens-beyond-Htol"),
        pytest.param(30.5, el.ClosedAlternative(S - 0.5 * HTOL), False, id="reopens-within-Htol"),
        pytest.param(30.5, el.ClosedAlternative(S), False, id="closed-at-S"),
        pytest.param(30.5, el.ClosedAlternative(math.nan), False, id="closed-lift-unknown"),
        pytest.param(30.5, OTHER_MOVES, True, id="other-moves"),
        pytest.param(TOP + 2.0 * HTOL, OTHER_MOVES, False, id="other-moves-above-top"),
    ],
)
def test_the_held_band_and_its_closed_state(
    lift: float, closed: el.ClosedAlternative | None, accepted: bool
) -> None:
    """The rule as decided, at margin −Htol (the rule exactly): a running pump with lift in
    (S + Htol, s²H₀,max + Htol] is accepted when its closed state is shown not to hold, its own
    rule re-opening it beyond Htol or another element's rule moving; below S + Htol it is
    accepted as before, and everywhere else it is flagged."""
    problem = el.pump_state_problem("on", CURVE, 1.0, "running", Q, lift, -HTOL, closed)
    assert (problem is None) == accepted, problem


@pytest.mark.parametrize("closed_lift", [S - 2.0 * HTOL, S - 0.5 * HTOL, S, 30.3])
def test_a_closed_state_shows_the_hold_when_its_own_no_flow_test_fails(closed_lift: float) -> None:
    """The closed state's own rule shows the hold exactly when the law's no_flow test rejects
    that closed state at the same margin: the hold is never accepted while the law would
    accept the pump closed."""
    own = el.pump_state_problem("on", CURVE, 1.0, "no_flow", 0.0, closed_lift, -HTOL)
    held = el.pump_state_problem(
        "on", CURVE, 1.0, "running", Q, 30.5, -HTOL, el.ClosedAlternative(closed_lift)
    )
    assert (held is None) == (own is not None), (own, held)


@pytest.mark.parametrize(
    ("lift", "closed", "accepted"),
    [
        pytest.param(30.5, REOPENS, True, id="clear"),
        pytest.param(S + 0.03, REOPENS, False, id="within-margin-of-S"),
        pytest.param(TOP - 0.03, REOPENS, False, id="within-margin-of-top"),
        pytest.param(30.5, el.ClosedAlternative(S - 0.03), False, id="closed-within-margin"),
        pytest.param(30.5, el.ClosedAlternative(S - 0.06), True, id="closed-beyond-margin"),
        pytest.param(S - 0.06, None, True, id="below-S-as-before"),
        pytest.param(S - 0.03, REOPENS, False, id="ambiguous-as-before"),
    ],
)
def test_a_positive_margin_keeps_every_inequality_clear(
    lift: float, closed: el.ClosedAlternative | None, accepted: bool
) -> None:
    """At STATE_MARGIN (0.05 m, the derivations' clearance) every inequality must clear it:
    lift − S, s²H₀,max − lift and S − lift_closed. A lift within 0.05 m of S is flagged
    whatever the closed state, as before 1.6.5."""
    problem = el.pump_state_problem("on", CURVE, 1.0, "running", Q, lift, el.STATE_MARGIN, closed)
    assert (problem is None) == accepted, problem


@pytest.mark.parametrize("margin", MARGINS)
def test_the_other_pump_states_are_unchanged(margin: float) -> None:
    """No forward flow, an 'off' pump, the no_flow test and the dead end at zero flow are as
    before 1.6.5, whatever closed state is given."""
    for q in (0.0, -0.001):
        assert el.pump_state_problem("on", CURVE, 1.0, "running", q, 30.5, margin, REOPENS)
    assert el.pump_state_problem("off", CURVE, 1.0, "running", Q, 30.5, margin, REOPENS)
    assert el.pump_state_problem("off", CURVE, 1.0, "off", 0.0, 30.5, margin) is None
    assert el.pump_state_problem("on", CURVE, 1.0, "no_flow", 0.0, 30.3, margin) is None
    assert el.pump_state_problem("on", CURVE, 1.0, "no_flow", 0.0, 29.5, margin)
    assert el.pump_state_problem("on", CURVE, 1.0, "running", 0.0, S, margin) is None  # dead end


@pytest.mark.parametrize("margin", MARGINS)
def test_a_speed_controlled_pump_is_never_held(margin: float) -> None:
    """CLAUDE.md D11: a flow-controlled pump at maximum speed is the fixed-speed pump at s_max,
    running only within S_max; on the PumpLine at R2 31.5 m its running point (the drooping
    curve's, s_max = 1) lies above S_max = 30 m, and it is flagged both by the unchanged
    ``controlled_pump_state_problem`` and by ``state_problems``, which never holds it."""
    point = rp.rule_ii_point(rp.line("drooping", rp.SHUTOFF_LESS_HALF))
    control = flow_control(0.05, 0.5)
    pl = dm.PumpLine(dm.DROOPING, rp.SHUTOFF_LESS_HALF, control=control)
    assert point.head - S >= el.STATE_MARGIN
    assert el.controlled_pump_state_problem(
        "on", CURVE, control, 1.0, "max_speed", point.flow, point.head, margin
    )
    project, flows, egl = pump_line_answer(pl, point.flow)
    [component] = [c for c in project.components if c.id == "PU"]
    assert isinstance(component, Pump)
    assert not nc.may_be_held(project, component, flows, egl, "max_speed", margin)
    assert nc.state_problems(project, flows, egl, {"PU": "max_speed"}, margin)


# --------------------------------------------------------------------------- the PumpLine


@pytest.mark.parametrize(("shape", "h2"), HELD)
def test_a_held_pump_on_the_pump_line_is_accepted(shape: str, h2: float) -> None:
    """At its running point (one stable forward root, brentq) the pump's lift exceeds S + Htol,
    so the rule before 1.6.5 flags it; closed, the static rise h2 − 2 m is at least 0.5 m
    below S, so it re-opens. ``state_problems`` solves that closed state itself (fsolve on the
    suite's laws: lift the static rise, no other element) and accepts the pump at margin −Htol."""
    pl = rp.line(shape, h2)
    point = rp.rule_ii_point(pl)
    curve = dm.curve(pl.points)
    assert point.head - el.shutoff_head(curve, 1.0) > HTOL
    assert point.head - el.highest_head(curve, 1.0) <= HTOL
    assert el.pump_state_problem("on", curve, 1.0, "running", point.flow, point.head, -HTOL)
    project, flows, egl = pump_line_answer(pl, point.flow)
    closed = nc.closed_alternative(project, flows, egl, {"PU": "running"}, "PU", -HTOL)
    assert closed is not None
    assert closed.lift == pytest.approx(dm.static_rise(h2), abs=1.0e-9)
    assert closed.changes == ()
    assert problems(pl, point.flow, "running", -HTOL, closed=None) == []
    assert problems(pl, point.flow, "running", -HTOL, closed=el.ClosedAlternative(29.0)) == []


@pytest.mark.parametrize(("shape", "h2"), HELD)
def test_a_held_pump_at_state_margin(shape: str, h2: float) -> None:
    """At STATE_MARGIN the same points are accepted exactly when the running point's head
    clears both S and s²H₀,max by 0.05 m (the closed lift, 29.0 or 29.5 m, clears S): the
    drooping curve at 31.5 m (30.398 m), rising (32.694 m) and two_maxima (30.378 m); not the
    drooping curve at 31.0 m (30.042 m, 0.042 m above S) nor flat_top and rise_level, whose
    running point lies on their 31 m flat top."""
    pl = rp.line(shape, h2)
    point = rp.rule_ii_point(pl)
    curve = dm.curve(pl.points)
    clear = min(point.head - el.shutoff_head(curve, 1.0), el.highest_head(curve, 1.0) - point.head)
    assert clear >= el.STATE_MARGIN or clear < el.STATE_MARGIN - 1.0e-3  # not at the edge
    found = problems(pl, point.flow, "running", el.STATE_MARGIN, closed=None)
    assert (found == []) == (clear >= el.STATE_MARGIN), found
    accepted = {"drooping-31.5", "rising-31.5", "two_maxima-31.5"}
    assert (found == []) == (f"{shape}-{h2}" in accepted)


@pytest.mark.parametrize("shape", [s for s in rp.SHAPES if s != "droop_then_rise"])
def test_a_static_rise_at_the_shutoff_head_shows_nothing(shape: str) -> None:
    """R2 32.0 m: closed, the lift equals S, which the law's no_flow test accepts within Htol,
    so it cannot show the closed state inconsistent and the running point stays flagged (1.6.5
    holds it, EPANET 2.2 re-opening a closed pump at a head of at most S)."""
    pl = rp.line(shape, rp.AT_SHUTOFF)
    point = rp.rule_ii_point(pl)
    assert dm.static_rise(rp.AT_SHUTOFF) == S
    assert el.pump_state_problem("on", dm.curve(pl.points), 1.0, "no_flow", 0.0, S, -HTOL) is None
    assert problems(pl, point.flow, "running", -HTOL, closed=None)


@pytest.mark.parametrize("shape", [s for s in rp.SHAPES if s != "droop_then_rise"])
def test_cs2s_band_stays_at_no_flow(shape: str) -> None:
    """R2 32.3 m (CS-2's band): the static rise 30.3 m lies above S and within the highest
    point, so the closed state holds. No flow with every port at its reservoir's head is
    accepted as before; the pump reported running at its first stable forward root is
    flagged, since its closed state (solved: lift 30.3 m, nothing else) does not move."""
    pl = rp.line(shape, rp.IN_BAND)
    assert rp.band_problem(pl) is None
    zero = rp.port_heads(pl, 0.0)
    project = pl.project()
    assert nc.state_problems(project, {"L1": 0.0, "L2": 0.0}, zero, {"PU": "no_flow"}, -HTOL) == []
    [root, *_] = [r for r in rp.forward_roots(pl) if r.stable]
    assert root.head - S > el.STATE_MARGIN
    assert el.in_held_band(dm.curve(pl.points), 1.0, root.flow, root.head, -HTOL)
    project, flows, egl = pump_line_answer(pl, root.flow)
    closed = nc.closed_alternative(project, flows, egl, {"PU": "running"}, "PU", -HTOL)
    assert closed is not None
    assert closed.lift == pytest.approx(dm.static_rise(rp.IN_BAND), abs=1.0e-9)
    assert closed.changes == ()
    for margin in (-HTOL, el.STATE_MARGIN):
        assert problems(pl, root.flow, "running", margin, closed=None)


@pytest.mark.parametrize(
    ("h2", "l1", "l2"),
    [
        pytest.param(rp.SHUTOFF_LESS_HALF, 5.0, 5.0, id="short-line-31.5"),
        pytest.param(31.0, 10.0, 20.0, id="31.0"),
    ],
)
def test_a_running_point_above_the_highest_point_is_flagged(
    h2: float, l1: float, l2: float
) -> None:
    """The rising curve, whose end tangent rises past its 33 m highest point: on 5 m and 5 m
    at R2 31.5 m its one forward root lies at 37.6 m; on the 10 m and 20 m line at R2 31.0 m
    at 33.043 m, beyond its last point, 0.043 m above s²H₀,max. Closed, the rule re-opens it
    (static rise below S), yet the law flags it: its head is above s²H₀,max + Htol."""
    pl = rp.line("rising", h2, l1=l1, l2=l2)
    stable = [r for r in rp.forward_roots(pl) if r.stable]
    assert len(stable) == 1
    [point] = stable
    top = rp.highest_head(pl.points, 1.0)
    assert point.head - top > 0.04
    assert dm.static_rise(h2) < S - el.STATE_MARGIN
    for margin in (-HTOL, el.STATE_MARGIN):
        assert problems(pl, point.flow, "running", margin, closed=None)
        assert problems(pl, point.flow, "running", margin, closed=REOPENS)


# --------------------------------------------------------------------------- another element moves

H_R1 = dm.H_R1
D = dm.D
CHECK_VALVE_K = el.valve_k("check", None, D)
"""K of the swing check valve on the 0.1 m bore: fluids' K_swing_check_valve_Crane(D)."""


def signed_flow(loss: Callable[[float], float], dh: float) -> float:
    """The flow q whose (odd, increasing) loss is dh, by brentq; 0 at dh = 0."""
    if dh == 0.0:
        return 0.0
    hi = 1.0e-6
    while abs(loss(math.copysign(hi, dh))) < abs(dh):
        hi *= 2.0
    lo, up = sorted((0.0, math.copysign(hi, dh)))
    root: float = brentq(lambda q: loss(q) - dh, lo, up, xtol=1.0e-18, rtol=1.0e-15)
    return root


@dataclass(frozen=True)
class TeeLine:
    """R1 (2 m) → L1 (1 m) → PU (CS-2's drooping curve) → L2 (1 m) → T (an ideal tee: its three
    ports share one EGL) → L3 (l3 of d3) → R2 (h2); T:branch → L4 (2 m) → CV (a swing check
    valve, cracking pressure 0, the Crane K) → L5 (2 m) → R3 (h3); all at elevation 0, every
    pipe 0.1 m but L3 (test inputs).

    Running, with pump flow Q: H_T = H_R1 − h_L1(Q) + H(Q) − h_L2(Q); T sends Q3 to R2 and Q4
    through CV to R3, h_L3(Q3) = H_T − h2 and h_L4(Q4) + K v₄|v₄|/2g + h_L5(Q4) = H_T − h3, and
    continuity Q = Q3 + Q4 (``running_points``). Closed: no flow in L1 and L2, and the one path
    R3 → CV → T → R2 carries Q4 = −Q3 (``closed_tee_head``)."""

    h2: float
    h3: float
    d3: float
    l3: float

    @property
    def lines(self) -> dict[str, Line]:
        return {
            "L1": Line(D, 1.0),
            "L2": Line(D, 1.0),
            "L3": Line(self.d3, self.l3),
            "L4": Line(D, 2.0),
            "L5": Line(D, 2.0),
        }

    def loss(self, line: str) -> Callable[[float], float]:
        return lambda q: self.lines[line].head_loss(q, dm.NU)

    def branch_loss(self, q: float) -> float:
        """EGL(T) − H_R3 through L4, CV (open) and L5, signed like q."""
        return self.loss("L4")(q) + el.valve_loss(CHECK_VALVE_K, q, D) + self.loss("L5")(q)

    def outflows(self, h_t: float) -> tuple[float, float]:
        """(Q3, Q4) leaving T at head h_t."""
        return signed_flow(self.loss("L3"), h_t - self.h2), signed_flow(
            self.branch_loss, h_t - self.h3
        )

    def tee_head(self, q: float) -> float:
        return H_R1 - self.loss("L1")(q) + el.pump_head(CURVE, 1.0, q) - self.loss("L2")(q)

    def running_points(self) -> list[float]:
        """Every forward root of Q − Q3 − Q4 over the curve's data (a grid of 3,000, brentq)."""

        def residual(q: float) -> float:
            return q - sum(self.outflows(self.tee_head(q)))

        grid = [float(q) for q in np.linspace(1.0e-4, 0.03, 3001)]
        values = [residual(q) for q in grid]
        return [
            float(brentq(residual, a, b, xtol=1.0e-18, rtol=1.0e-15))
            for a, b, fa, fb in zip(grid, grid[1:], values, values[1:], strict=False)
            if fa * fb < 0.0
        ]

    def running_point(self) -> float:
        """The root on the curve's falling stretch (Q above its 0.01 m³/s peak, H'(Q) < 0),
        the stable one; the other root lies on the rising stretch below the peak."""
        [q] = [q for q in self.running_points() if q > 0.01]
        return q

    def closed_tee_head(self) -> float:
        """H_T with PU closed and CV open: Q3 + Q4 = 0, between h2 and h3 (brentq)."""
        lo, hi = sorted((self.h2, self.h3))
        root: float = brentq(lambda h: sum(self.outflows(h)), lo, hi, xtol=1.0e-14, rtol=1.0e-15)
        return root

    def answer(self, q: float) -> tuple[dict[str, float], dict[str, float]]:
        """Flows and port EGLs with pump flow q (q = 0: PU closed, CV open)."""
        h_t = self.tee_head(q) if q != 0.0 else self.closed_tee_head()
        q3, q4 = self.outflows(h_t)
        flows = {"L1": q, "L2": q, "L3": q3, "L4": q4, "L5": q4}
        egl = {
            "R1:port_1": H_R1,
            "PU:suction": H_R1 - self.loss("L1")(q),
            "PU:discharge": h_t + self.loss("L2")(q),
            "T:run_inlet": h_t,
            "T:run_outlet": h_t,
            "T:branch": h_t,
            "CV:inlet": h_t - self.loss("L4")(q4),
            "CV:outlet": self.h3 + self.loss("L5")(q4),
            "R2:port_1": self.h2,
            "R3:port_1": self.h3,
        }
        return flows, egl

    def project(self) -> Project:
        components: list[Component] = [
            reservoir("R1", 0.0, H_R1),
            pump("PU", 0.0, "C1"),
            ideal_tee("T", 0.0),
            check_valve("CV", 0.0, "check"),
            reservoir("R2", 0.0, self.h2),
            reservoir("R3", 0.0, self.h3),
        ]
        ends = {
            "L1": ("R1:port_1", "PU:suction"),
            "L2": ("PU:discharge", "T:run_inlet"),
            "L3": ("T:run_outlet", "R2:port_1"),
            "L4": ("T:branch", "CV:inlet"),
            "L5": ("CV:outlet", "R3:port_1"),
        }
        return make_project(
            "ref-held-pump-tee-line",
            "A held pump whose closed state moves a check valve",
            custom_fluid(dm.FLUID_NAME, dm.RHO, dm.MU),
            components,
            [self.lines[cid].connect(cid, *ends[cid]) for cid in ends],
            pump_library=[CURVE],
        )


MOVES = TeeLine(h2=31.5, h3=32.4, d3=0.05, l3=400.0)
"""R2 below and R3 above H_R1 + S = 32 m: closed with CV open, R3 drives flow back through CV."""
STAYS = TeeLine(h2=32.5, h3=32.2, d3=0.1, l3=20.0)
"""Both above 32 m, R2 the higher: closed with CV open, R2 drives flow forward through CV."""
STATES = {"PU": "running", "CV": "open"}


def check_answer(
    line: "TeeLine | CheckValveLine", flows: dict[str, float], egl: dict[str, float]
) -> None:
    """The closed form against the project JSON: every connection's energy equation, both
    elements' laws and continuity hold, and every flow is turbulent (D8: Colebrook)."""
    project = line.project()
    model = nc.our_model(project)
    assert all(abs(r) <= 1.0e-9 for r in nc.energy_residuals(project, flows, egl, model).values())
    states = STATES if flows["L1"] != 0.0 else {"PU": "no_flow", "CV": "open"}
    laws = nc.element_residuals(project, flows, egl, states, model)
    assert all(abs(r) <= 1.0e-9 for r in laws.heads.values()), laws.heads
    assert all(abs(r) <= 1.0e-15 for r in laws.flows.values()), laws.flows
    q_max = max(abs(q) for q in flows.values())
    assert all(abs(n) <= 1.0e-12 * q_max for n in nc.net_inflow(project, flows).values())
    for cid, q in flows.items():
        if q != 0.0:
            dv.require_regime(q, line.lines[cid].d, dm.NU, "turbulent")


def test_a_closed_state_that_moves_a_check_valve_shows_the_hold() -> None:
    """MOVES: running at its stable root PU's lift lies 0.73 m above S, CV open forward. With PU
    closed and CV open (its reported state) T sits at 32.399 m, so PU's own rule would keep it
    closed (lift 30.399 m > S + STATE_MARGIN) but CV carries flow backwards (from R3), where its
    rule closes it: the closed state does not hold. (With CV closed too, T is at R2's 31.5 m and
    PU's lift 29.5 m re-opens it: PU has no consistent state.) The reference solves that closed
    state, finds CV's move and accepts PU at both margins; without CV's move it would flag it."""
    q = MOVES.running_point()
    flows, egl = MOVES.answer(q)
    check_answer(MOVES, flows, egl)
    lift = egl["PU:discharge"] - egl["PU:suction"]
    assert S + el.STATE_MARGIN <= lift <= TOP - el.STATE_MARGIN
    assert flows["L4"] > 0.0
    assert egl["CV:inlet"] - egl["CV:outlet"] > el.STATE_MARGIN
    closed_flows, closed_egl = MOVES.answer(0.0)
    check_answer(MOVES, closed_flows, closed_egl)
    closed_lift = closed_egl["PU:discharge"] - closed_egl["PU:suction"]
    assert closed_lift - S > el.STATE_MARGIN  # its own rule shows nothing
    assert closed_flows["L4"] < -1.0e-4  # CV backwards
    assert MOVES.h2 - H_R1 < S  # CV closed too: PU re-opens
    project = MOVES.project()
    for margin in (-HTOL, el.STATE_MARGIN):
        closed = nc.closed_alternative(project, flows, egl, STATES, "PU", margin)
        assert closed is not None
        assert closed.lift == pytest.approx(closed_lift, abs=1.0e-9)
        assert [c.split(":")[0] for c in closed.changes] == ["CV"]
        assert nc.state_problems(project, flows, egl, STATES, margin) == []
        only_own = {"PU": el.ClosedAlternative(closed.lift)}
        assert nc.state_problems(project, flows, egl, STATES, margin, closed=only_own)


def test_a_closed_state_in_which_nothing_moves_keeps_the_pump_flagged() -> None:
    """STAYS: running at its stable root PU's lift lies 0.56 m above S, CV open forward. With PU
    closed and CV open, T sits at 32.313 m: PU's lift 30.313 m exceeds S, and CV still carries
    flow forward (to R3), so no rule moves; the closed state holds, 1.6.5 closes PU, and the law
    flags PU reported running at either margin."""
    q = STAYS.running_point()
    flows, egl = STAYS.answer(q)
    check_answer(STAYS, flows, egl)
    lift = egl["PU:discharge"] - egl["PU:suction"]
    assert S + el.STATE_MARGIN <= lift <= TOP - el.STATE_MARGIN
    closed_flows, closed_egl = STAYS.answer(0.0)
    check_answer(STAYS, closed_flows, closed_egl)
    closed_lift = closed_egl["PU:discharge"] - closed_egl["PU:suction"]
    assert closed_lift - S > el.STATE_MARGIN
    assert closed_flows["L4"] > 1.0e-3  # CV forward
    project = STAYS.project()
    for margin in (-HTOL, el.STATE_MARGIN):
        closed = nc.closed_alternative(project, flows, egl, STATES, "PU", margin)
        assert closed is not None
        assert closed.lift == pytest.approx(closed_lift, abs=1.0e-9)
        assert closed.changes == ()
        [problem] = nc.state_problems(project, flows, egl, STATES, margin)
        assert problem.startswith("PU: is not clearly running")


# --------------------------------------------------------------------------- a valve that stays

BAND_SHAPES = [s for s in rp.SHAPES if s != "droop_then_rise"]
"""The shapes CS-2's band is tested on (``test_cs2s_band_stays_at_no_flow``)."""
D6_FLOW_FLOOR = 1.0e-9
"""m³/s: CLAUDE.md D6's flow floor (``test_reference_cases``); D6 heads: 0.5 % or 0.01 m."""
P_SET = 20.0 * dm.RHO * dv.G
"""Pa: a PRV's or PSV's gauge setpoint, 20 m of test liquid A at elevation 0 (a test input)."""
QTOL = el.QTOL


def zero_flow_moves(q: float) -> list[tuple[str, str | None, str | None]]:
    """(what, its transition at tol = Htol, the expected move) for a check valve (cracking 0),
    a PRV and a PSV (P_SET, elevation 0, ideal: hml = 0) at flow q, each head written from
    EPANET 2.2's hydstatus.c (tag v2.2) with h_set = ``setpoint_head`` at q, 0.5·Htol inside or
    2·Htol beyond each threshold; a reverse flow −2·Qtol beside them."""
    rho = dm.RHO
    cv = check_valve("CV", 0.0, "check")
    prv = control_valve("PRV", 0.0, "prv", P_SET)
    psv = control_valve("PSV", 0.0, "psv", P_SET)
    h = el.setpoint_head(0.0, P_SET, rho, q, D)
    inside, beyond, reverse = 0.5 * HTOL, 2.0 * HTOL, -2.0 * QTOL

    def move(
        valve: CheckValve | ControlValve, state: str, h_in: float, h_out: float, flow: float = q
    ) -> str | None:
        return el.valve_move(valve, state, flow, h_in, h_out, rho, HTOL, D, D)

    return [
        # cvstatus: |dh| <= Htol keeps it (lines 197-200); dh < −Htol (193) or q < −Qtol closes it
        ("cv open, no head", move(cv, "open", h, h), None),
        ("cv open, reverse head inside", move(cv, "open", h, h + inside), None),
        ("cv open, reverse head beyond", move(cv, "open", h, h + beyond), "closed"),
        ("cv open, reverse flow", move(cv, "open", h, h, reverse), "closed"),
        ("cv closed, forward head inside", move(cv, "closed", h + inside, h), None),
        ("cv closed, forward head beyond", move(cv, "closed", h + beyond, h), "open"),
        # prvstatus ACTIVE: H1 − hml < Hset − Htol opens it (275); OPEN: H2 >= Hset + Htol (281)
        ("prv active, inlet inside", move(prv, "active", h - inside, h), None),
        ("prv active, inlet beyond", move(prv, "active", h - beyond, h), "open"),
        ("prv active, reverse flow", move(prv, "active", h + 1.0, h, reverse), "closed"),
        ("prv open, outlet inside", move(prv, "open", h + inside, h + inside), None),
        ("prv open, outlet beyond", move(prv, "open", h + beyond, h + beyond), "active"),
        ("prv open, reverse flow", move(prv, "open", h - 1.0, h - 1.0, reverse), "closed"),
        # psvstatus ACTIVE: H2 + hml > Hset + Htol opens it (335); OPEN: H1 < Hset − Htol (341)
        ("psv active, outlet inside", move(psv, "active", h, h + inside), None),
        ("psv active, outlet beyond", move(psv, "active", h, h + beyond), "open"),
        ("psv active, reverse flow", move(psv, "active", h, h - 1.0, reverse), "closed"),
        ("psv open, inlet inside", move(psv, "open", h - inside, h - inside), None),
        ("psv open, inlet beyond", move(psv, "open", h - beyond, h - beyond), "active"),
        ("psv open, reverse flow", move(psv, "open", h + 1.0, h + 1.0, reverse), "closed"),
    ]


@pytest.mark.parametrize("q", [0.0, 0.5 * QTOL, -0.5 * QTOL])
def test_a_valve_at_zero_flow_keeps_its_status_within_htol(q: float) -> None:
    """A check valve, PRV or PSV open (or active) at |Q| ≤ Qtol keeps its status while its head
    test lies within Htol, as EPANET 2.2's cvstatus, prvstatus and psvstatus keep it, though
    its state test finds it not clearly open; beyond Htol, or on a reverse flow beyond Qtol, its
    rule moves it (``element_laws.valve_move`` at tol = Htol, the rules exactly). The held
    pump's closed state counts these moves, not the state tests (``closed_alternative``)."""
    for what, got, want in zero_flow_moves(q):
        assert got == want, what
    h = el.setpoint_head(0.0, P_SET, dm.RHO, q, D)
    cv, psv = check_valve("CV", 0.0, "check"), control_valve("PSV", 0.0, "psv", P_SET)
    assert el.valve_state_problem(cv, "open", q, h, h, dm.RHO, -HTOL, D, D)
    assert el.valve_state_problem(psv, "open", q, h, h, dm.RHO, -HTOL, D, D)


@dataclass(frozen=True)
class CheckValveLine:
    """CS-2's band with a discharge check valve, the usual arrangement: R1 (2 m) → L1 (10 m) →
    PU (an item II shape) → L2 (2 m) → CV (a swing check valve, cracking pressure 0, the Crane
    K) → L3 (18 m) → R2 (h2), every pipe 0.1 m, all at elevation 0 (test inputs): the PumpLine
    with its 20 m discharge split around the valve.

    Running with flow Q: H(Q) = (h2 − H_R1) + h_L1(Q) + h_L2(Q) + K v|v|/2g + h_L3(Q)
    (``running_point``). Closed (Q = 0): no pipe loses anything and the open CV's law gives
    EGL_in − EGL_out = h_c = 0, so every port from PU's discharge to R2 sits at h2 and PU's
    lift is the static rise h2 − H_R1. There EPANET 2.2's cvstatus leaves the open CV open
    (hydstatus.c:197-200: |dh| ≤ Htol and q ≥ −Qtol keep its status) and, at h2 32.3 m (a
    lift of 30.3 m, above S), pumpstatus keeps PU closed: the closed state holds."""

    shape: str
    h2: float = rp.IN_BAND

    @property
    def points(self) -> rp.Points:
        return rp.SHAPES[self.shape]

    @property
    def lines(self) -> dict[str, Line]:
        return {"L1": Line(D, 10.0), "L2": Line(D, 2.0), "L3": Line(D, 18.0)}

    def loss(self, line: str, q: float) -> float:
        return self.lines[line].head_loss(q, dm.NU)

    def system_head(self, q: float) -> float:
        """H_sys(Q): the static rise and every loss from R1 to R2 through the open CV."""
        return (
            dm.static_rise(self.h2)
            + self.loss("L1", q)
            + self.loss("L2", q)
            + el.valve_loss(CHECK_VALVE_K, q, D)
            + self.loss("L3", q)
        )

    def running_point(self) -> float:
        """The first stable forward root of g(Q) = H(Q) − H_sys(Q) on the curve's data: a grid
        of 3,000 flows, brentq on each sign change; stable where the PCHIP's slope lies below
        H_sys' (a central difference of ``rp.SLOPE_STEP``), as ``rp.forward_roots`` reads it."""
        curve = dm.curve(self.points)
        fit = el.head_fit(curve)

        def g(q: float) -> float:
            return el.pump_head(curve, 1.0, q) - self.system_head(q)

        grid = [float(q) for q in np.linspace(1.0e-4, self.points[-1][0], 3001)]
        values = [g(q) for q in grid]
        for a, b, ga, gb in zip(grid, grid[1:], values, values[1:], strict=False):
            if ga * gb < 0.0:
                q = float(brentq(g, a, b, xtol=1.0e-18, rtol=1.0e-15))
                step = rp.SLOPE_STEP
                system_slope = (self.system_head(q + step) - self.system_head(q - step)) / (
                    2.0 * step
                )
                if fit.slope(q) < system_slope:
                    return q
        raise ValueError(f"{self.shape}: no stable forward root on the curve's data")

    def answer(self, q: float) -> tuple[dict[str, float], dict[str, float]]:
        """Flows and port EGLs with flow q through the line (q = 0: PU closed, CV open)."""
        h_cv_out = self.h2 + self.loss("L3", q)
        h_cv_in = h_cv_out + el.valve_loss(CHECK_VALVE_K, q, D)
        egl = {
            "R1:port_1": H_R1,
            "PU:suction": H_R1 - self.loss("L1", q),
            "PU:discharge": h_cv_in + self.loss("L2", q),
            "CV:inlet": h_cv_in,
            "CV:outlet": h_cv_out,
            "R2:port_1": self.h2,
        }
        return {"L1": q, "L2": q, "L3": q}, egl

    def project(self) -> Project:
        ends = {
            "L1": ("R1:port_1", "PU:suction"),
            "L2": ("PU:discharge", "CV:inlet"),
            "L3": ("CV:outlet", "R2:port_1"),
        }
        return make_project(
            "ref-held-pump-check-valve-line",
            "CS-2's band with a discharge check valve",
            custom_fluid(dm.FLUID_NAME, dm.RHO, dm.MU),
            [
                reservoir("R1", 0.0, H_R1),
                pump("PU", 0.0, "C1"),
                check_valve("CV", 0.0, "check"),
                reservoir("R2", 0.0, self.h2),
            ],
            [self.lines[cid].connect(cid, *ends[cid]) for cid in ends],
            pump_library=[dm.curve(self.points)],
        )


@pytest.mark.parametrize("shape", BAND_SHAPES)
def test_a_check_valve_open_at_zero_flow_does_not_show_the_hold(shape: str) -> None:
    """``CheckValveLine`` at CS-2's 32.3 m: running at its first stable forward root PU's lift
    lies in the held band, more than 0.05 m above S, and CV is open forward. Closed, PU's lift
    is the static rise 32.3 − 2 = 30.3 m, more than 0.05 m above S and within the highest
    point, so its own rule keeps it closed; CV is open at zero flow with no head across it,
    which EPANET 2.2's cvstatus leaves open. No rule moves (``status_moves`` at Htol finds
    nothing, though CV's state test calls it not clearly open): the closed state holds,
    CLAUDE.md D9 keeps PU closed, and the law flags PU reported running at either margin, as on
    the line without the valve (``test_cs2s_band_stays_at_no_flow``). Counting the open CV at
    Q ≤ Qtol as a change, as its state test would, accepted PU held running."""
    line = CheckValveLine(shape)
    curve = dm.curve(line.points)
    q = line.running_point()
    flows, egl = line.answer(q)
    check_answer(line, flows, egl)
    lift = egl["PU:discharge"] - egl["PU:suction"]
    assert lift - S > el.STATE_MARGIN
    assert el.in_held_band(curve, 1.0, q, lift, -HTOL)
    assert egl["CV:inlet"] - egl["CV:outlet"] > el.STATE_MARGIN  # CV clearly open, running
    closed_flows, closed_egl = line.answer(0.0)
    check_answer(line, closed_flows, closed_egl)
    closed_lift = closed_egl["PU:discharge"] - closed_egl["PU:suction"]
    assert closed_lift == pytest.approx(dm.static_rise(rp.IN_BAND), abs=1.0e-12)
    assert closed_lift - S > el.STATE_MARGIN  # its own rule keeps it closed
    assert el.highest_head(curve, 1.0) - closed_lift >= el.STATE_MARGIN
    assert closed_egl["CV:inlet"] - closed_egl["CV:outlet"] == 0.0  # no head across CV
    project = line.project()
    closed_states = {"PU": "no_flow", "CV": "open"}
    assert nc.status_moves(project, closed_flows, closed_egl, closed_states, HTOL) == []
    [ambiguous] = nc.state_problems(project, closed_flows, closed_egl, closed_states, -HTOL)
    assert ambiguous.startswith("CV: is not clearly open")  # its state test, not its rule
    for margin in (-HTOL, el.STATE_MARGIN):
        closed = nc.closed_alternative(project, flows, egl, STATES, "PU", margin)
        assert closed is not None
        assert closed.lift == pytest.approx(closed_lift, abs=1.0e-9)
        assert closed.changes == ()
        [problem] = nc.state_problems(project, flows, egl, STATES, margin)
        assert problem.startswith("PU: is not clearly running")
    [problem] = nc.state_problems(project, flows, egl, STATES, -HTOL)
    assert "no status rule moves" in problem  # the closed state was solved and holds


# --------------------------------------------------------------------------- the solver's answers

SOLVE = "/api/v1/solve"
_addresses = itertools.count(1)


@pytest.fixture(scope="module")
def client() -> TestClient:
    """A client address of this module's own (10.96.0.0/16): no rate-limit bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``); six requests."""
    n = next(_addresses)
    return TestClient(app, client=(f"10.96.{n // 256 % 256}.{n % 256}", 50000))


@pytest.mark.parametrize(("shape", "h2"), HELD)
def test_the_solvers_held_answer_follows_the_law(client: TestClient, shape: str, h2: float) -> None:
    """``POST /api/v1/solve`` on each held PumpLine point: PU running, and at the reported flows
    and EGLs ``state_problems`` (margin −Htol, the closed state solved by the reference) finds
    nothing wrong."""
    project = rp.line(shape, h2).project()
    body: dict[str, Any] = {
        "project": project.model_dump(mode="json", by_alias=True, exclude_none=True),
        "options": {"includeSystemCurve": False},
    }
    response: httpx.Response = client.post(SOLVE, json=body)
    assert response.status_code == 200, response.text[:2000]
    state = response.json()["solvedState"]
    assert state["converged"], state["convergence"]["message"]
    assert state["pumpResults"]["PU"]["status"] == "running"
    flows = {cid: link["flow"] for cid, link in state["linkResults"].items()}
    egl = {key: node["egl"] for key, node in state["nodeResults"].items()}
    assert nc.state_problems(project, flows, egl, {"PU": "running"}, -HTOL) == []


@pytest.mark.parametrize("shape", BAND_SHAPES)
def test_the_solver_keeps_the_pump_closed_behind_a_check_valve(shape: str) -> None:
    """``solve_project`` on each ``CheckValveLine`` at CS-2's 32.3 m: PU at no flow, not held
    running; every flow zero (D6's floor); R1's side at 2 m and R2's at 32.3 m (D6). At zero
    flow CV may be reported open, PU's discharge and CV's ports at 32.3 m and PU's lift the
    static rise 30.3 m, or closed with PU around a closed-off section, which has no heads and
    CV no result (SDD §4.10): two zero-flow labels of one answer (CLAUDE.md D13). Either way no
    status rule moves: open, EPANET 2.2's rules keep PU and CV where they are reported
    (``status_moves`` at Htol); closed off, a level of the section holds both closed
    (``free_levels``: any level in (H_R1 + S, h2 + Htol] = (32, 32.3001] m)."""
    line = CheckValveLine(shape)
    project = line.project()
    result = solve_project(project)
    assert result.converged, result.convergence.message
    assert result.pump_results["PU"].status == "no_flow"
    flows = {cid: link.flow for cid, link in result.link_results.items()}
    egl = {key: node.egl for key, node in result.node_results.items()}
    assert all(abs(q) <= D6_FLOW_FLOOR for q in flows.values()), flows
    for key, want in (("R1:port_1", H_R1), ("PU:suction", H_R1), ("R2:port_1", line.h2)):
        assert egl[key] == pytest.approx(want, rel=0.005, abs=0.01), key
    states = {"PU": "no_flow"}
    if "CV" in result.valve_results:
        assert result.valve_results["CV"].state == "open"
        for key in ("PU:discharge", "CV:inlet", "CV:outlet"):
            assert egl[key] == pytest.approx(line.h2, rel=0.005, abs=0.01), key
        lift = egl["PU:discharge"] - egl["PU:suction"]
        assert lift == pytest.approx(dm.static_rise(line.h2), rel=0.005, abs=0.01)
        states["CV"] = "open"
        assert nc.status_moves(project, flows, egl, states, HTOL) == []
    else:
        assert "PU:discharge" not in egl
        assert "CV:inlet" not in egl
        assert egl["CV:outlet"] == pytest.approx(line.h2, rel=0.005, abs=0.01)
        assert free_level_problems(project, flows, egl, states, nc.our_model(project)) == []
