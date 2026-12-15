"""PUMP_FLOW_REVERSAL's words and details for a pump held at no flow (loose ends CS-1, CS-2;
docs/proposals/loose-ends.md §3).

CS-1: where a side of the pump is closed off, the flag's details name it (``closedOff``:
'suction', 'discharge' or 'both', as PUMP_SETPOINT_NOT_MET's do); where the system head across
the pump exceeds its shutoff head with both sides' heads known, there is no ``closedOff``. Such a
dead-headed pump's words say only what holds for every dead-head, whatever closed its side (a check
valve, or a PRV its rule closed): the side, its shutoff head, and that it is held at no flow, not
that flow would reverse or that a system head exceeds its shutoff head (proposal solver-limits.md
§3 D7).

CS-2: a pump held at no flow by a head across it above its shutoff head but not above its
curve's highest point (s² × the highest point's head, at s × its flow, whatever the curve does
after that point: it may fall, rise again or stay level; the end tangent beyond the last point is
not taken): EPANET 2.2's rule, which the solver keeps (the owner's decision of 2026-10-23, TSD
§12), compares the head with the shutoff head only, so it does not look for a running point the
curve may have above its shutoff head. The flag claims no reverse flow there, names no part of
the curve (the running point may lie on its rising part), and gives the peak (``peakHead``,
``peakFlow``); the pump's trace says the same. Above the peak, at or below the shutoff head, or on
a curve highest at zero flow, the words stay as they were.

Expected values come from the inputs: the curve's points (its shutoff head H₀(0) and its peak are
points), the affinity laws H = s² H₀, Q = s Q₀, and, at no flow, the reservoir levels (no pipe
loss at zero flow, so the head across the pump is the levels' difference; a dead-headed pump
develops its shutoff head). The running points the band leaves unfound are found here with the
closed forms of ``test_m3_solve`` (Darcy–Weisbach with ``fluids`` Colebrook, SciPy's PCHIP
through the points) and ``brentq``.
"""

import math
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from fluids.constants import g
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.pumps import PumpCurve
from opensolve_pipe.models.results import Flag, SolvedState
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver.pumps import PumpCurveModel
from opensolve_pipe.services.solver.results import _Mapper

from .helpers import connection, custom_fluid, make_project, reservoir
from .test_m3_solve import (
    FLOWS,
    HEADS,
    L1,
    MU,
    P_VAP,
    RHO,
    D,
    curve_head,
    foot_valve_line,
    pipe_head,
    pump,
    pump_curve,
    pump_line,
    valve,
)
from .test_speed_control import flow_control
from .test_speed_control import pump_line as controlled_line

DROOP = [30.0, 31.0, 28.0, 20.0]
"""m at FLOWS (0, 0.01, 0.02, 0.03 m³/s): a drooping curve, 30 m shutoff, 31 m peak at 0.01
(test input, loose ends CS-2)."""
RISING = [30.0, 31.0, 32.0, 33.0]
"""m at FLOWS: a curve that rises to its last point, 30 m shutoff, 33 m highest at 0.03 (test
input; the CS-2 skeptic's F3)."""
LEVEL = [30.0, 31.0, 31.0, 31.0]
"""m at FLOWS: a curve that rises, then stays level to its last point; its highest head 31 m is
first reached at 0.01 (test input; F3)."""
L2_SHORT = 20.0
"""m: the discharge pipe of CS-2's line."""
R1 = 2.0
"""m: the suction reservoir's level in ``pump_line`` and ``foot_valve_line``."""
OLD_WORDS = "flow would reverse, and the pump's check holds it at zero"
PEAK_WORDS = "but not its curve's peak"
STATUS_RULE = (
    "the solver's status rule (EPANET 2.2's) compares the head with the shutoff head, so it "
    "does not look for a running point the curve may have above its shutoff head, and the "
    "pump's check holds it at zero"
)
"""The band's closing words (loose ends CS-2, as revised after review)."""
TRACE_OLD = "and its integral check stops the reverse flow (EPANET 2.2 pumpstatus)."


def reversal(result: SolvedState) -> Flag:
    [flag] = [f for f in result.flags if f.code == "PUMP_FLOW_REVERSAL"]
    assert (flag.component_id, flag.severity) == ("PU", "invalid")
    return flag


def held_note(result: SolvedState) -> str:
    """The pump's trace note on why it is held at no flow."""
    [note] = [n for n in result.trace.elements["PU"].notes if n.startswith("Held at no flow")]
    return note


def g10(x: float) -> str:
    """A number as the trace prints it (10 significant digits)."""
    return f"{x:.10g}"


def band_message(rise: str, shutoff: str, speed: str, peak: str, at: str) -> str:
    return (
        f"pump 'PU': the system head across it ({rise} m) exceeds its shutoff head ({shutoff} m "
        f"at speed {speed}) but not its curve's peak ({peak} m at {at} m³/s); {STATUS_RULE}"
    )


def band_note(rise: float, shutoff: float, peak: float, at: float) -> str:
    return (
        "Held at no flow: the system head across the pump exceeds its shutoff head, "
        f"EGL_d − EGL_s = {g10(rise)} m > s² H₀(0) = {g10(shutoff)} m (EPANET 2.2 pumpstatus). "
        f"The curve's highest head is not below it, s² H₀,peak = {g10(peak)} m ≥ EGL_d − EGL_s "
        f"= {g10(rise)} m (its highest point, at s Q₀,peak = {g10(at)} m³/s), so a running point "
        "may exist where the curve is above its shutoff head, which this rule does not look "
        "for; the pump's integral check holds it at zero flow."
    )


def old_note(rise: float, shutoff: float) -> str:
    """The trace note outside the band, as it was before loose ends A2."""
    return (
        "Held at no flow: the system head across the pump exceeds its shutoff head, "
        f"EGL_d − EGL_s = {g10(rise)} m > s² H₀(0) = {g10(shutoff)} m, {TRACE_OLD}"
    )


def running_points(
    heads: list[float], rise: float, brackets: list[tuple[float, float]]
) -> list[float]:
    """The flows where the curve's head equals the static rise plus both pipes' losses (the
    line of ``pump_line`` with L2_SHORT), one in each bracket, by the closed forms and brentq;
    each bracket is checked to hold a sign change first."""

    def surplus(q: float) -> float:
        return curve_head(q, 1.0, heads) - (rise + pipe_head(q, L1, D) + pipe_head(q, L2_SHORT, D))

    roots: list[float] = []
    for lo, hi in brackets:
        assert surplus(lo) * surplus(hi) < 0.0, (lo, hi)
        roots.append(brentq(surplus, lo, hi, xtol=1e-15))
    return roots


# ------------------------------------------------------------------ CS-1: the side closed off


def test_a_closed_foot_valve_names_the_suction() -> None:
    """R1 (2 m) -> foot valve -> PU -> R2 (40 m): 38 m above the 32 m shutoff head HEADS[0],
    the foot valve closes and the pump runs dead-headed, its suction closed off."""
    result = foot_valve_line(40.0)
    assert result.converged
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow, pu.operating_head) == ("no_flow", 0.0, HEADS[0])
    flag = reversal(result)
    assert flag.details == {"headRise": HEADS[0], "shutoffHead": HEADS[0], "closedOff": "suction"}
    assert flag.message == (
        "pump 'PU': its suction is closed off, so it runs dead-headed at its shutoff head "
        "(32 m at speed 1) and is held at no flow"
    )


def discharge_check_line(*, foot_valve: bool) -> SolvedState:
    """R1 (2 m) -> S1 (5 m) [-> CF (foot valve) -> S2 (5 m)] -> PU -> D1 (5 m) -> CV (check
    valve) -> D2 (200 m) -> R2 (40 m): 38 m above the 32 m shutoff head holds CV shut."""
    comps = [reservoir("R1", level=R1), pump(), valve("CV", "check"), reservoir("R2", level=40.0)]
    conns = [
        connection("D1", ("PU", "discharge"), ("CV", "inlet"), length=5.0),
        connection("D2", ("CV", "outlet"), ("R2", "port_1"), length=200.0),
    ]
    if foot_valve:
        comps.append(valve("CF", "check"))
        conns += [
            connection("S1", ("R1", "port_1"), ("CF", "inlet"), length=5.0),
            connection("S2", ("CF", "outlet"), ("PU", "suction"), length=5.0),
        ]
    else:
        conns.append(connection("S1", ("R1", "port_1"), ("PU", "suction"), length=5.0))
    return solve_project(make_project(comps, conns, pump_library=[pump_curve()]))


def test_a_discharge_check_valve_held_shut_names_the_discharge() -> None:
    result = discharge_check_line(foot_valve=False)
    assert result.converged
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow, pu.operating_head) == ("no_flow", 0.0, HEADS[0])
    assert "CV" in [f.component_id for f in result.flags if f.code == "CHECK_VALVE_CLOSED"]
    flag = reversal(result)
    assert flag.details == {
        "headRise": HEADS[0],
        "shutoffHead": HEADS[0],
        "closedOff": "discharge",
    }
    assert flag.message == (
        "pump 'PU': its discharge is closed off, so it runs dead-headed at its shutoff head "
        "(32 m at speed 1) and is held at no flow"
    )


def test_both_sides_closed_off_say_both() -> None:
    """A foot valve and a discharge check valve: both shut, the pump has no result, and its flag
    says both sides are closed off, in words and in its details. The words claim no system head
    above its shutoff head, which no head on either side shows (proposal solver-limits.md §3
    D7)."""
    result = discharge_check_line(foot_valve=True)
    assert result.converged
    assert "PU" not in result.pump_results
    flag = reversal(result)
    assert flag.details == {"shutoffHead": HEADS[0], "closedOff": "both"}
    assert flag.message == (
        "pump 'PU': both its sides are closed off, so it is held at no flow (its shutoff head: "
        "32 m at speed 1)"
    )


def closed_prv_line(*, foot_valve: bool) -> SolvedState:
    """R1 (2 m) [-> S1 (5 m) -> CV (foot valve) -> S2 (5 m)] or [-> L1 (5 m)] -> PU -> L2 (5 m)
    -> PRV V set at 5 m of water -> L3 (200 m) -> R2 (10 m) (test inputs; layout D of proposal
    solver-limits.md §3 D7): R2's 10 m beyond V's outlet is above its setting, so its rule closes
    it, and the pump runs dead-headed behind it, though the static rise, 8 m, is far below its
    32 m shutoff head HEADS[0]: no flow would reverse through the pump with V open, and no system
    head exceeds its shutoff head."""
    comps = [
        reservoir("R1", level=R1),
        pump(),
        valve("V", "prv", setpoint=5.0 * RHO * g),
        reservoir("R2", level=10.0),
    ]
    conns = [
        connection("L2", ("PU", "discharge"), ("V", "inlet"), length=5.0),
        connection("L3", ("V", "outlet"), ("R2", "port_1"), length=200.0),
    ]
    if foot_valve:
        comps.append(valve("CV", "check"))
        conns += [
            connection("S1", ("R1", "port_1"), ("CV", "inlet"), length=5.0),
            connection("S2", ("CV", "outlet"), ("PU", "suction"), length=5.0),
        ]
    else:
        conns.append(connection("L1", ("R1", "port_1"), ("PU", "suction"), length=5.0))
    project = make_project(
        comps, conns, pump_library=[pump_curve()], fluid=custom_fluid(RHO, MU, P_VAP)
    )
    return solve_project(project)


@pytest.mark.parametrize(
    ("foot_valve", "details", "message"),
    [
        (
            False,
            {"headRise": HEADS[0], "shutoffHead": HEADS[0], "closedOff": "discharge"},
            "pump 'PU': its discharge is closed off, so it runs dead-headed at its shutoff head "
            "(32 m at speed 1) and is held at no flow",
        ),
        (
            True,
            {"shutoffHead": HEADS[0], "closedOff": "both"},
            "pump 'PU': both its sides are closed off, so it is held at no flow (its shutoff "
            "head: 32 m at speed 1)",
        ),
    ],
    ids=["discharge", "both"],
)
def test_a_pump_behind_a_closed_prv_is_not_said_to_reverse(
    foot_valve: bool, details: dict[str, Any], message: str
) -> None:
    """Proposal solver-limits.md §3 D7: behind a PRV its rule closes (``closed_prv_line``), the
    pump is held at no flow, dead-headed, and its flag (PUMP_FLOW_REVERSAL, invalid, details as
    before) said that flow would reverse and that the pump's check holds it at zero, or with a
    foot valve too, that the system head exceeds its shutoff head; neither is true here. The
    words say only what holds for every dead-head: the side closed off, the shutoff head, and
    that it is held at no flow."""
    result = closed_prv_line(foot_valve=foot_valve)
    assert result.converged
    [closed] = [f for f in result.flags if f.code == "CONTROL_VALVE_SETPOINT_NOT_MET"]
    assert (closed.component_id, closed.details["state"]) == ("V", "closed")
    flag = reversal(result)
    assert flag.details == details
    assert flag.message == message
    assert "would reverse" not in flag.message
    assert "exceeds its shutoff head" not in flag.message
    assert "check holds" not in flag.message


def test_a_system_head_above_the_shutoff_head_names_no_side() -> None:
    """R1 (2 m) -> PU -> R2 (40 m), no check valve: the head across the pump at no flow is the
    levels' difference, 38 m, above HEADS[0] = 32 m, with both sides' heads known."""
    result = pump_line(40.0)
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)
    flag = reversal(result)
    assert set(flag.details) == {"headRise", "shutoffHead"}
    assert flag.details["headRise"] == pytest.approx(40.0 - R1, abs=1e-12)
    assert flag.details["shutoffHead"] == HEADS[0]
    assert flag.message == (
        "pump 'PU': the system head across it (38 m) exceeds its shutoff head (32 m at speed "
        f"1); {OLD_WORDS}"
    )


# ------------------------------------------------------------- CS-2: the band below the peak


def test_a_drooping_curve_inside_its_band_claims_no_reverse_flow() -> None:
    """R2 at 32.3 m: 30.3 m across the pump, above the 30 m shutoff head DROOP[0] but not the
    31 m peak DROOP[1] at FLOWS[1]. The pump is held at no flow (EPANET 2.2's rule, kept), and
    the curve meets the system twice, once on its rising part and once on its falling part, so
    the flag says a running point may exist and names neither part."""
    result = pump_line(32.3, l2=L2_SHORT, heads=DROOP)
    assert result.converged
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)  # the value is unchanged
    assert pu.operating_head == pytest.approx(32.3 - R1, abs=1e-12)
    flag = reversal(result)
    assert flag.details == {
        "headRise": pu.operating_head,
        "shutoffHead": DROOP[0],
        "peakHead": DROOP[1],
        "peakFlow": FLOWS[1],
    }
    assert flag.message == band_message("30.3", "30", "1", "31", "0.01")
    assert "reverse" not in flag.message
    assert "falling" not in flag.message

    # Curve head = static rise + pipe losses: one root below the peak's flow (the rising part;
    # Re >= 4000 from 0.001 m³/s, as pipe_head asserts), one between it and the next point's.
    rising, falling = running_points(DROOP, 32.3 - R1, [(0.001, FLOWS[1]), (FLOWS[1], FLOWS[2])])
    assert 0.001 < rising < FLOWS[1] < falling < FLOWS[2]


@pytest.mark.parametrize("h2", [33.5, 40.0])
def test_a_drooping_curve_above_its_peak_keeps_the_old_words(h2: float) -> None:
    """R2 at 33.5 m or 40 m: 31.5 m or 38 m across, above the 31 m peak: flow would reverse."""
    result = pump_line(h2, l2=L2_SHORT, heads=DROOP)
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)
    flag = reversal(result)
    assert set(flag.details) == {"headRise", "shutoffHead"}
    assert flag.details["headRise"] == pytest.approx(h2 - R1, abs=1e-12)
    assert flag.message.endswith(f"exceeds its shutoff head (30 m at speed 1); {OLD_WORDS}")
    assert PEAK_WORDS not in flag.message


SPEED = 0.9
"""A fixed speed other than rated (test input): shutoff 0.81 × 30 = 24.3 m, peak 0.81 × 31 =
25.11 m at 0.9 × 0.01 = 0.009 m³/s."""


def test_the_band_scales_with_speed_by_the_affinity_laws() -> None:
    """At speed 0.9, R2 at 26.7 m (24.7 m across) lies in the band; the rated-speed band's
    30.3 m lies above the peak at 0.9 and keeps the old words."""
    result = pump_line(R1 + 24.7, speed=SPEED, l2=L2_SHORT, heads=DROOP)
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow, pu.speed) == ("no_flow", 0.0, SPEED)
    flag = reversal(result)
    assert set(flag.details) == {"headRise", "shutoffHead", "peakHead", "peakFlow"}
    assert flag.details["shutoffHead"] == pytest.approx(SPEED**2 * DROOP[0], rel=1e-15)
    assert flag.details["peakHead"] == pytest.approx(SPEED**2 * DROOP[1], rel=1e-15)
    assert flag.details["peakFlow"] == pytest.approx(SPEED * FLOWS[1], rel=1e-15)
    assert flag.message == band_message("24.7", "24.3", "0.9", "25.11", "0.009")

    above = reversal(pump_line(32.3, speed=SPEED, l2=L2_SHORT, heads=DROOP))
    assert set(above.details) == {"headRise", "shutoffHead"}
    assert above.message.endswith(f"(24.3 m at speed 0.9); {OLD_WORDS}")


def test_a_curve_rising_to_its_last_point_is_in_the_band() -> None:
    """RISING: 30.3 m across (R2 at 32.3 m), above the 30 m shutoff head but not the 33 m of
    the last point, its highest. Held at no flow, the band's words and the last point as the
    peak; the curve meets the system twice, both times on its rising part (F1, F3)."""
    result = pump_line(32.3, l2=L2_SHORT, heads=RISING)
    assert result.converged
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)
    assert pu.operating_head == pytest.approx(32.3 - R1, abs=1e-12)
    flag = reversal(result)
    assert flag.details == {
        "headRise": pu.operating_head,
        "shutoffHead": RISING[0],
        "peakHead": RISING[3],
        "peakFlow": FLOWS[3],
    }
    assert flag.message == band_message("30.3", "30", "1", "33", "0.03")
    first, second = running_points(RISING, 32.3 - R1, [(0.001, FLOWS[1]), (FLOWS[1], FLOWS[2])])
    assert 0.001 < first < FLOWS[1] < second < FLOWS[2]  # where the curve rises throughout


@pytest.mark.parametrize("h2", [R1 + 32.9, R1 + 33.5])
def test_a_rising_curve_at_and_beyond_its_last_point(h2: float) -> None:
    """RISING: 32.9 m across lies in the band (30, 33] m; 33.5 m lies above the last point's
    33 m, where only the end tangent (extrapolation beyond the curve's data, PUMP_OUTSIDE_CURVE)
    rises further, which is not taken: the old words."""
    result = pump_line(h2, l2=L2_SHORT, heads=RISING)
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)
    flag = reversal(result)
    rise = h2 - R1
    assert flag.details["headRise"] == pytest.approx(rise, abs=1e-12)
    if rise <= RISING[3]:
        assert (flag.details["peakHead"], flag.details["peakFlow"]) == (RISING[3], FLOWS[3])
        assert flag.message == band_message(f"{rise:g}", "30", "1", "33", "0.03")
    else:
        assert set(flag.details) == {"headRise", "shutoffHead"}
        assert flag.message.endswith(f"(30 m at speed 1); {OLD_WORDS}")


def test_a_curve_level_to_its_last_point_takes_the_first_highest_point() -> None:
    """LEVEL: 30.5 m across (R2 at 32.5 m), above the 30 m shutoff head but not the 31 m first
    reached at 0.01 m³/s; the curve meets the system on its rising part and on its level part."""
    result = pump_line(R1 + 30.5, l2=L2_SHORT, heads=LEVEL)
    assert result.converged
    pu = result.pump_results["PU"]
    assert (pu.status, pu.operating_flow) == ("no_flow", 0.0)
    flag = reversal(result)
    assert (flag.details["peakHead"], flag.details["peakFlow"]) == (LEVEL[1], FLOWS[1])
    assert flag.message == band_message("30.5", "30", "1", "31", "0.01")
    first, second = running_points(LEVEL, 30.5, [(0.001, FLOWS[1]), (FLOWS[1], FLOWS[3])])
    assert 0.001 < first < FLOWS[1] < second < FLOWS[3]


def test_a_curve_highest_at_zero_flow_keeps_the_old_words() -> None:
    """HEADS falls from its 32 m shutoff head: 32.5 m across (R2 at 34.5 m) exceeds it."""
    result = pump_line(R1 + 32.5)
    flag = reversal(result)
    assert set(flag.details) == {"headRise", "shutoffHead"}
    assert flag.message.endswith(f"(32 m at speed 1); {OLD_WORDS}")


def test_a_speed_controlled_pump_at_maximum_speed_in_the_band() -> None:
    """A flow setpoint on the drooping curve (it passes the ψ test: 2 H₀ − x H₀' > 0) with a
    maximum speed of 0.9: held at no flow at that speed, 24.7 m across, inside the band at 0.9.
    The PUMP_FLOW_REVERSAL flag gives the peak at the speed reported; PUMP_SETPOINT_NOT_MET
    keeps its words and has no closedOff (no side is closed off)."""
    points = list(zip(FLOWS, DROOP, strict=True))
    project = controlled_line(R1, R1 + 24.7, flow_control(0.01), speed=SPEED, points=points)
    result = solve_project(project)
    assert result.converged
    pu = result.pump_results["PU"]
    assert pu.control is not None
    assert (pu.status, pu.control.state, pu.speed, pu.operating_flow) == (
        "no_flow",
        "no_flow",
        SPEED,
        0.0,
    )
    flag = reversal(result)
    assert flag.details["peakHead"] == pytest.approx(SPEED**2 * DROOP[1], rel=1e-15)
    assert flag.details["peakFlow"] == pytest.approx(SPEED * FLOWS[1], rel=1e-15)
    assert "closedOff" not in flag.details
    assert PEAK_WORDS in flag.message
    assert STATUS_RULE in flag.message
    [not_met] = [f for f in result.flags if f.code == "PUMP_SETPOINT_NOT_MET"]
    assert "closedOff" not in not_met.details
    assert "exceeds its shutoff head at its maximum speed 0.9" in not_met.message
    note = held_note(result)
    assert note.startswith(
        "Held at no flow: the system head across the pump exceeds its shutoff head, "
        f"EGL_d − EGL_s = {g10(pu.operating_head)} m > s² H₀(0) = "
        f"{g10(flag.details['shutoffHead'])} m (EPANET 2.2 pumpstatus). The curve's highest "
        f"head is not below it, s² H₀,peak = {g10(flag.details['peakHead'])} m"
    )
    assert "reverse" not in note


# ------------------------------------------------------------------ the pump's trace note


@pytest.mark.parametrize(
    ("heads", "h2", "speed", "peak"),
    [
        (DROOP, 32.3, 1.0, (31.0, 0.01)),
        (DROOP, R1 + 24.7, SPEED, (SPEED**2 * 31.0, SPEED * 0.01)),
        (RISING, 32.3, 1.0, (33.0, 0.03)),
        (LEVEL, R1 + 30.5, 1.0, (31.0, 0.01)),
    ],
)
def test_the_trace_note_in_the_band_claims_no_reverse_flow(
    heads: list[float], h2: float, speed: float, peak: tuple[float, float]
) -> None:
    """In the band the trace keeps the inequality that held the pump closed and adds the one
    that puts the head in the band, the curve's highest head not below it, with its flow."""
    result = pump_line(h2, speed=speed, l2=L2_SHORT, heads=heads)
    pu = result.pump_results["PU"]
    shutoff = speed * speed * heads[0]
    note = held_note(result)
    assert note == band_note(pu.operating_head, shutoff, peak[0], peak[1])
    assert "reverse" not in note
    assert "falling" not in note
    # the inequalities it states hold for the reported values
    assert shutoff < pu.operating_head <= peak[0]


@pytest.mark.parametrize(
    ("heads", "h2", "speed"),
    [
        (DROOP, 33.5, 1.0),  # above the peak
        (DROOP, 32.3, SPEED),  # above the peak at speed 0.9
        (RISING, R1 + 33.5, 1.0),  # above the last point
        (HEADS, R1 + 32.5, 1.0),  # highest at zero flow
        (HEADS, 40.0, 1.0),
    ],
)
def test_the_trace_note_outside_the_band_is_unchanged(
    heads: list[float], h2: float, speed: float
) -> None:
    result = pump_line(h2, speed=speed, l2=L2_SHORT, heads=heads)
    pu = result.pump_results["PU"]
    assert pu.status == "no_flow"
    assert held_note(result) == old_note(pu.operating_head, speed * speed * heads[0])


# ------------------------------------------------------------------ the peak (pumps.py)


def model(points: list[tuple[float, float]]) -> PumpCurveModel:
    data: dict[str, Any] = {
        "id": "C1",
        "name": "test pump",
        "points": [{"flow": q, "head": h} for q, h in points],
    }
    return PumpCurveModel(PumpCurve.model_validate(data))


@pytest.mark.parametrize(
    ("points", "peak"),
    [
        (list(zip(FLOWS, DROOP, strict=True)), (31.0, 0.01)),
        # A flat top: the first point with the highest head.
        ([(0.0, 30.0), (0.01, 31.0), (0.02, 31.0), (0.03, 20.0)], (31.0, 0.01)),
        # Falls after the peak, then rises again: the peak is still a point's.
        ([(0.0, 30.0), (0.01, 31.0), (0.02, 28.0), (0.03, 29.0)], (31.0, 0.01)),
        # Starting above zero flow on a rising start tangent: H₀(0) below the first point.
        ([(0.005, 30.0), (0.01, 31.0), (0.02, 28.0)], (31.0, 0.01)),
        # Rising, or level, to the last point: its highest point all the same (the end tangent
        # beyond the last point is not taken). Round one returned None for these two.
        ([(0.0, 10.0), (0.01, 15.0), (0.02, 20.0)], (20.0, 0.02)),
        ([(0.0, 30.0), (0.01, 31.0), (0.02, 31.0)], (31.0, 0.01)),
        # The shutoff head is the highest head: none.
        (list(zip(FLOWS, HEADS, strict=True)), None),
        # Level from zero flow: no point above the shutoff head.
        ([(0.0, 30.0), (0.01, 30.0), (0.02, 25.0)], None),
        # Starting above zero flow on a falling start tangent: H₀(0) above every point.
        ([(0.01, 30.0), (0.02, 28.0), (0.03, 20.0)], None),
    ],
)
def test_the_highest_point_is_the_first_point_with_the_highest_head_above_the_shutoff(
    points: list[tuple[float, float]], peak: tuple[float, float] | None
) -> None:
    curve = model(points)
    for s in (1.0, 0.7):
        found = curve.highest_point(s)
        if peak is None:
            assert found is None
        else:
            assert found is not None
            assert (found.head, found.flow) == (s * s * peak[0], peak[1] * s)


@pytest.mark.parametrize("s", [1.0, SPEED, 0.5])
@pytest.mark.parametrize("heads", [DROOP, RISING, LEVEL])
def test_the_band_is_above_the_shutoff_head_and_not_above_the_peak(
    heads: list[float], s: float
) -> None:
    """``peak_not_exceeded`` at its edges: the shutoff head itself and any head below it are
    outside the band (a no-flow pump whose head is not above its shutoff head is not held by
    the status rule's inequality: the CS-2 skeptic's F4), as is any head above the peak; the
    next double above the shutoff head and the peak's own head are inside."""
    curve = model(list(zip(FLOWS, heads, strict=True)))
    shutoff = curve.shutoff_head(s)
    assert shutoff == s * s * heads[0]
    peak = curve.highest_point(s)
    assert peak is not None
    for head in (shutoff - 5.0, shutoff - 1e-9, math.nextafter(shutoff, -math.inf), shutoff):
        assert curve.peak_not_exceeded(head, s) is None, head
    for head in (math.nextafter(shutoff, math.inf), 0.5 * (shutoff + peak.head), peak.head):
        assert curve.peak_not_exceeded(head, s) == peak, head
    for head in (math.nextafter(peak.head, math.inf), peak.head + 1e-9, peak.head + 5.0):
        assert curve.peak_not_exceeded(head, s) is None, head
    # a curve highest at zero flow has no band
    falling = model(list(zip(FLOWS, HEADS, strict=True)))
    for head in (HEADS[0] - 1.0, HEADS[0], HEADS[0] + 1e-9, HEADS[0] + 5.0):
        assert falling.peak_not_exceeded(s * s * head, s) is None


@pytest.mark.parametrize("head", [29.5, DROOP[0]])
def test_a_no_flow_flag_at_or_below_the_shutoff_head_gets_no_band_words(head: float) -> None:
    """The flag's own band test, at a head across the pump not above its shutoff head with no
    side closed off. No converged network was found that holds a pump at no flow so (a closed
    pump stays closed only while the head across it exceeds its shutoff head,
    ``status.pump_status``), so the flag is built here for a stand-in pump with the drooping
    curve: it gets no peak and no band words. Its "exceeds" is wrong at such a head; that
    message predates loose ends A2 and is left as it was."""
    stand_in = SimpleNamespace(
        component=SimpleNamespace(id="PU"), curve=model(list(zip(FLOWS, DROOP, strict=True)))
    )
    flag = _Mapper.no_flow_flag(cast(Any, None), cast(Any, stand_in), 1.0, head, None)
    assert flag.details == {"headRise": head, "shutoffHead": DROOP[0]}
    assert flag.message == (
        f"pump 'PU': the system head across it ({head:g} m) exceeds its shutoff head (30 m at "
        f"speed 1); {OLD_WORDS}"
    )
    inside = _Mapper.no_flow_flag(cast(Any, None), cast(Any, stand_in), 1.0, 30.3, None)
    assert inside.message == band_message("30.3", "30", "1", "31", "0.01")


def test_the_curves_highest_head_up_to_its_last_point_is_a_point_or_its_shutoff_head() -> None:
    """The proof in ``PumpCurveModel.highest_point``, checked on 150 random curves (3 to 8
    points, some starting above zero flow): the head the solver evaluates, sampled densely over
    0 <= x <= x_last, never exceeds max(H₀(0), the points' heads), and SciPy's PCHIP through the
    points (a fresh interpolant) agrees with it at every sample inside the points. The highest
    point is found exactly where the highest point's head is above H₀(0), whatever follows it."""
    rng = np.random.default_rng(20261129)
    for _ in range(150):
        n = int(rng.integers(3, 9))
        flows = np.round(np.cumsum(rng.uniform(0.002, 0.02, n)), 6)
        if rng.random() < 0.5:
            flows = flows - flows[0]  # the first point at zero flow
        assert np.all(np.diff(flows) > 0.0)
        heads = np.round(rng.uniform(5.0, 60.0, n), 3)
        curve = model(list(zip(flows.tolist(), heads.tolist(), strict=True)))
        shutoff = curve.shutoff_head(1.0)
        xs = np.concatenate([np.linspace(0.0, flows[-1], 1201), flows])
        sampled = max(curve.head(float(x), 1.0)[0] for x in xs)
        bound = max(shutoff, float(heads.max()))
        assert sampled <= bound + 1e-12 * max(bound, 1.0)
        ref = PchipInterpolator(flows, heads)
        inside = xs[xs >= flows[0]]
        values = np.array([curve.head(float(x), 1.0)[0] for x in inside])
        assert np.allclose(values, ref(inside), rtol=0.0, atol=1e-12)
        found = curve.highest_point(1.0)
        top = float(heads.max())
        assert (found is not None) == (top > shutoff)
        if found is not None:
            assert (found.head, found.flow) == (top, float(flows[int(np.argmax(heads))]))
            assert found.head > shutoff
