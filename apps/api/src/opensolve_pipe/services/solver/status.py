"""Outer loop: link statuses and branch losses around the GGA inner solve (design §5).

repeat (at most 30 counted times, build-v1.md §3; iterations that only hold or release
zero-flow branch legs are not counted, see ``run_outer_loop``):
    inner GGA solve with the current link modes and branch K values
    update branch flow patterns and K values from the solved flow split
    update pump, check-valve and control-valve statuses from the solved Q and H
until no status and no branch pattern changed, and every branch K from the correlation at the
solved split is within 1e-4 of the K the solve used (its path loss within 1e-6 m)

Both are updated in the same pass, except after a cycle that involves a branch: a status
decided on heads computed with the branch losses of the previous flow pattern can flip back
and forth, so from then on the statuses wait until no branch changes (sequential mode).

The status rules are EPANET 2.2's (``src/hydstatus.c`` of the v2.2 tag, quoted with line
numbers in the research notes), written for our nodal unknown, the EGL: H1, H2 are the EGLs at
the valve's inlet and outlet ports, a check valve's head difference is measured above its
cracking head, and a PRV/PSV setpoint head is the static setpoint plus the port's velocity
head, H_set = z + p_set/(ρg) + v²/(2g) (design §5.3). EPANET evaluates the same rules on heads
without velocity head. HTOL and QTOL play the roles of EPANET's Htol and Qtol. Five
departures (CLAUDE.md D9), each stated where it applies: an FCV closes on reverse flow (design
§12) where EPANET's XFCV would pass it; an active FCV opens once the head across it is below its
fully open loss (``fcv_status``) where EPANET waits for a reverse head; a control valve whose
supply or outlet side has no fixed head is closed (``GgaResult.starved_links``) where EPANET
would report an ill-conditioned matrix; closed elements next to a closed-off section, which has
no head of its own here (EPANET keeps a 1/CBIG conductance across closed links), are re-tested
against the heads that section can take at zero flow, within the zero-flow band of any Crane
branch leg held at zero flow beside it (``zero_flow_openings``); and a fixed-speed pump on a
curve that rises above its shutoff head, whose running point lies above that head (EPANET's
pumpstatus closes it) while closed its rule re-opens it, is held running, its head test against
its curve's highest point, unless its closed state holds with every other element's status as
solved (``_no_fixed_point``, ``_closed_state_holds``; EPANET 2.2 rejects such a curve, error 227).
A section that carries flow with no fixed head (``GgaResult.floating_sections``) has exact head
differences on a free level; the rules use its heads where they test differences only, and test
the PRVs and PSVs in it, or in a closed-off section, over the levels it can take
(``_update_controls``).
A section that no fixed head reaches but whose assigned flows do not sum to zero
(``GgaResult.disconnected_sections``, TSD §4.8) has no steady state: its level would run away
(down with a net demand, up with a net supply), so the closed elements around it whose rules
open at such a level are re-opened (``disconnected_openings``); with none, the solve is
reported as not converged, naming its assigned-flow nodes and the elements closed around it.

EPANET applies the PRV/PSV rules at every Newton iteration; here statuses change between inner
solves. An active state with no solution (the inner solve fails) therefore falls back first to
the states the valve rules give at that solve's early iterate (``_check_changes``), then to
EPANET's badvalve options (``_open_bad_valves``).

Statuses fixed by the user (pump 'off', isolation valve 'isolated', check valve 'locked_open'
or 'locked_closed', control valve 'failed_open' or 'failed_closed', relief valve
'locked_closed') never change. Active control valves start ACTIVE (EPANET 2.2
hydraul.c:136-140), and so do speed-controlled pumps that are on; an active relief valve starts
CLOSED, its normal state (proposal pressure-relief-valve.md decision 11), except in a
system-curve point, where it starts OPEN as a check valve does (§3.5); every other element
starts OPEN.

Relief valves (proposal pressure-relief-valve.md §3.4): the check valve's rule (EPANET 2.2
cvstatus) with the cracking head h_set = Δp_s/(ρ g) + z_in − z_out, so that at zero flow it opens
once the static pressure difference across it exceeds its set by ρ g Htol (a check valve's
cracking head has no elevation term and reads the EGL difference). Kind "relief" takes the check
branch wherever a rule is applied or a closed element is bounded, so every closed-off,
free-level, disconnected-section and system-curve rule applies to it as to a check valve.

Speed-controlled pumps (flow setpoint, CLAUDE.md D11; ``flow_pump_status``): ACTIVE carries the
setpoint as a fixed flow, the speed recovered afterwards (``pumps.operating_speed``); OPEN is
the pump at its maximum speed (its own law, exactly a fixed-speed pump at ``speed``);
MIN_SPEED runs it at its minimum speed (``LinkState.law``); CLOSED is the integral check at
maximum speed. Every rule compares flows and head differences only, as the fixed pump's, check
valve's and FCV's do, so the closed-off and floating-section logic applies to them unchanged.

Oscillation: a status vector (statuses and branch patterns) that returns to one solved
before, other than the previous one, stops the loop with converged = false and the components
that changed in the cycle (design §5). Four fallbacks come first. Pump and valve statuses that
change together can step over the state that holds them all (a PSV and a pump, each rule
reacting to the other's previous state): the first cycle in which a step changed several of them
sends the loop back to the state just solved (on into the state it repeats when the step closing
the cycle changed one status, so that state's changes are split when they come round again), and
from then on one status changes per outer iteration (``_one_change``); a state reached again in
that mode goes back to the latest state where the rules asked for several changes and takes one
not taken there, if it leads to pump and valve statuses not yet reached (``_backtrack``). A branch
leg whose flow keeps reversing is held at zero flow while its port head lies between the
zero-flow limits of the patterns on either side (``_dead_band``); two such legs facing each
other across one pipe are held together while their bands overlap; held legs are released one
at a time, the furthest from a zero-flow solution first (``release_held_legs``), and at once
where the port lies in a disconnected section, whose level runs away beyond the band. A branch K
alternating between two values is held at the mean of the correlation's values at the two splits
only where the fluids function steps (K jumps) between them, and only while the solved split
stays between them; on a smooth stretch the update is under-relaxed instead. A fixed-speed pump
that its own rule closes when it runs above its shutoff head and re-opens when closed is held
running (the fifth departure above); one closed only on reverse flow, on a curve that rises at
zero flow, has its open state solved once more, since Newton's start can land on a reverse root
of the start tangent that a pump starting from rest never reaches (``_no_fixed_point``); where
that retry ends with the pump open at zero flow, a balance it does not keep (the head across it
its shutoff head), it is solved once more from its curve's highest point's flow
(``_forward_flow``, method 1.6.6).

Which running point (method 1.6.7; CLAUDE.md D9: a pump started from rest reaches the lowest
stable root): on a rising part of its curve a running pump's slope in the Jacobian is the GGA's
floor (``gga.jacobian_slopes``), so Newton's step on its flow is long and takes the residual's
sign, at a tie the round-off one, which the linear solve's last bits decide and which differs
between processors' math libraries. So where a retry retries one pump and holds none, where the
loop would return converged with one open fixed-speed pump at zero flow on a curve that rises
there, and, with no such pump, where it would return with one such pump closed with the head
across it within the closed tie's band of its shutoff head (``closed_tie_band``: whether its rule
re-opened it may have been decided by round-off, of the inputs or of those bits), that pump's open
state starts from the first crossing of its own head balance at the scanned flows, the curve's
points and four equal parts of each rising piece, found by solves with its flow fixed as for its
system curve (``_first_running_point``); a pump so re-opened has its rule re-open it within the
band for the rest of the run (``_update_controls``' ``tied``). At convergence
only a pump whose sides both reach a reservoir or reference node through open elements is counted
(``_boundary_head_across``): one in a closed-off section has no head across it and is at no tie.
Where the run from there does not converge, the loop is run again without searching, as on 1.6.6,
and that answer stands (``run_outer_loop``). The result records every search that found no
crossing, every run the chain replaced and every pump solved from its curve's highest point's
flow (``OuterLoopResult.missed``, ``dropped``, ``forwarded``), whose iterations the counts include
and the trace and the methods summary explain, and why each pump was searched
(``OuterLoopResult.triggers``; CLAUDE.md D10). The solves of one curve's points search together at
most about as many solves at fixed flows as the curve has points (``search_allowance``).

A nearly closed valve before a dead end or an assigned flow (method 1.6.7; proposal
solver-limits.md §5 SB-1): its weight 1/(dh/dQ) in the Newton step is lost beside far larger
ones, the step is singular, and the solve fails though its steady state is determined. Where the
runs above end not converged and an inner solve met such a step on which a bridge step is
available (``gga.bridge_step``: every dangling bridge cut, its far part's flow from its own
continuity and its head from the bridge's own law), they run again taking bridge steps; that
answer stands where it converges, or where the first ended on a singular step and it ends for
another reason; otherwise the first stands (``run_outer_loop``). Within one API request (or one
call outside a request), once its runs again without a converged answer that stands outnumber
those that converged by two, its later solves take none and keep their first run's answer
(``rerun_bound``; the slice's review, F4, and F4-F1); a system curve's point outside the window
between its floor and its flow limit takes none at all, a solve read for a finding takes one
whenever it is due, and a group system curve's case and duty solves and a point's held-open
solves after one that failed so are not counted (``RerunRole``; the review of F4-F1). Where the
answer that stands did not converge, an active PRV or PSV whose active solve diverged on its
held head, or on a balance at it, and which the loop left out of that state is named before the
message (SB-4, ``_held_head_note``).
"""

import itertools
import math
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from functools import partial
from typing import Literal, NamedTuple

import numpy as np
from scipy.optimize import brentq

from ...models.components import (
    CheckValve,
    ControlValve,
    IsolationValve,
    ReliefValve,
    TeeBranch,
    WyeBranch,
)
from ...models.project import SolverOptions
from ...models.results import Flag
from .branches import (
    PATTERN_ZERO_RTOL,
    BranchGeometry,
    BranchSolution,
    branch_solution,
    crane_k,
    path_k,
)
from .budget import SolveDeadlineError, check_budget
from .builder import BuiltNetwork, PumpControlData, ValveData
from .elements import HeadOffsetLaw, ValveLaw
from .flags import make_flag
from .gga import (
    CONTINUITY_ATOL,
    CONTINUITY_RTOL,
    ENERGY_ROUNDOFF,
    SINGULAR,
    STEADY_DECLINE_ITERATIONS,
    BridgeSteps,
    FloatArray,
    GgaResult,
    SteadyDecline,
    UnresolvedRule,
    disconnected_message,
    solve_gga,
)
from .network import CLOSED, NORMAL, LinkMode, LinkState, law_of

MAX_OUTER_ITERATIONS = 30
"""Cap on status / branch-loss iterations (build-v1.md §3 decision table)."""
MAX_ITERATIONS_ALLOWED = next(
    int(bound)
    for rule in SolverOptions.model_fields["max_iterations"].metadata
    if (bound := getattr(rule, "le", None)) is not None
)
"""The largest Maximum iterations the schema allows (``SolverOptions.max_iterations``), which a
message on a solve still converging at its limit names (``_converging_words``)."""
HTOL = 1.0e-4
"""m. Head tolerance of the status rules (EPANET's Htol; a numerical choice, design §5)."""
QTOL = 1.0e-8
"""m³/s. Flow tolerance of the status rules (EPANET's Qtol; a numerical choice, design §5)."""
K_TOL = 1.0e-4
"""Branch K values have converged when they change by less than this (design §5)."""
OFFSET_TOL = 1.0e-6
"""m. ... and the branch path losses they give by less than this (design §5)."""


class Status(StrEnum):
    OPEN = "open"
    """Open; a speed-controlled pump at its maximum speed."""
    CLOSED = "closed"
    ACTIVE = "active"
    """A control valve, or a speed-controlled pump, holding its setpoint."""
    MIN_SPEED = "min_speed"
    """A speed-controlled pump at its minimum speed (CLAUDE.md D11)."""


ControlKind = Literal["pump", "isolation", "check", "relief", "prv", "psv", "fcv"]
ONE_WAY = ("check", "relief")
"""The kinds whose rule is EPANET 2.2 cvstatus with a cracking head (``check_valve_status``)."""

RULES = {
    "fcv": "an FCV passes neither reverse flow nor more than its setpoint",
    "prv": (
        "a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is "
        "above its setting"
    ),
    "psv": (
        "a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall "
        "below its setting"
    ),
    "check": "a check valve passes no reverse flow",
    "relief": (
        "a relief valve passes no reverse flow, and no flow while the pressure difference across "
        "it is below its set pressure"
    ),
    "pump": "a pump passes no reverse flow, nor any flow against more than its shutoff head",
}
"""What each status rule that can close an element allows through, in words."""
KIND_NAMES = {
    "fcv": "FCV",
    "prv": "PRV",
    "psv": "PSV",
    "check": "check valve",
    "relief": "relief valve",
    "isolation": "valve",
    "pump": "pump",
}
"""How a message names an element of each kind."""
FIXED_CLOSED = {
    "off": "off",
    "isolated": "isolated",
    "locked_closed": "locked closed",
    "failed_closed": "failed closed",
}
"""The statuses a user sets that close an element, in words."""


# --------------------------------------------------------------------------- status rules


def check_valve_status(status: Status, dh: float, q: float, cracking_head: float) -> Status:
    """Check valve: EPANET 2.2 cvstatus (hydstatus.c:177-202), with dh = H_in − H_out
    measured above the cracking head h_c (design §5.2)::

        if |dh − h_c| > Htol:  CLOSED if dh − h_c < −Htol or Q < −Qtol, else OPEN
        else:                  CLOSED if Q < −Qtol, else unchanged
    """
    excess = dh - cracking_head
    if abs(excess) > HTOL:
        if excess < -HTOL or q < -QTOL:
            return Status.CLOSED
        return Status.OPEN
    if q < -QTOL:
        return Status.CLOSED
    return status


def cracking_head_overflows(data: ValveData) -> bool:
    """An active check or stop-check valve whose cracking head h_c = Δp_c/(ρ g) is not a finite
    number (proposals/solver-limits.md §5 SB-3): above the largest double, which the schema's
    cracking pressure (up to 1e7 Pa) reaches in a density below about 5.67e-303 kg/m³. No head
    can exceed it, so ``check_valve_status`` never opens the valve (dh − h_c = −inf, or NaN
    against a head running away to ±inf, which keeps it closed); it starts closed
    (``initial_controls``) and stays closed, the state its rule gives at the finite side of the
    edge, where h_c is the largest double. Started open, its law h_c + c Q|Q| was not a finite
    number at the first iterate and the solve stopped as diverged (to 1.6.6). The cracking head
    of a valve the user locked is 0 (``builder``), so it is never one."""
    return isinstance(data.component, CheckValve) and not math.isfinite(data.cracking_head)


def cracking_head_overflow_words(data: ValveData, density: float) -> str:
    """Why such a valve's cracking head has no value (``cracking_head_overflows``), for its flag
    and trace: '…, at a cracking pressure of 1e+06 Pa and the fluid's density of 5e-305 kg/m³,
    is above the largest floating-point number (1.79769e+308 m)'. No text prints 'inf'."""
    valve = data.component
    assert isinstance(valve, CheckValve)
    return (
        f"at a cracking pressure of {valve.cracking_pressure:g} Pa and the fluid's density of "
        f"{density:g} kg/m³, is above the largest floating-point number "
        f"({float(np.finfo(np.float64).max):.6g} m)"
    )


def pump_status(status: Status, gain: float, q: float, shutoff: float) -> Status:
    """Running pump: EPANET 2.2 pumpstatus (hydstatus.c:234-235: XHEAD if the head gain
    exceeds s²·Hmax + Htol) and linkstatus re-opening XHEAD pumps for the next check
    (hydstatus.c:131-136), with design §5.1's reverse-flow test and re-open threshold::

        OPEN   -> CLOSED if gain > s²H₀(0) + Htol or Q < −Qtol
        CLOSED -> OPEN   if gain <= s²H₀(0)
    """
    if status is Status.OPEN:
        if gain > shutoff + HTOL or q < -QTOL:
            return Status.CLOSED
        return Status.OPEN
    return Status.OPEN if gain <= shutoff else Status.CLOSED


def held_pump_status(status: Status, gain: float, q: float, shutoff: float, peak: float) -> Status:
    """A fixed-speed pump held running above its shutoff head (``_no_fixed_point``; CLAUDE.md
    D9, a deliberate departure from EPANET 2.2): ``pump_status`` with its curve's highest point
    s²H₀,max (``PumpCurveModel.highest_point``) in place of its shutoff head while it runs::

        OPEN   -> CLOSED if gain > s²H₀,max + Htol or Q < −Qtol
        CLOSED -> OPEN   if gain <= s²H₀(0)
    """
    return pump_status(status, gain, q, peak if status is Status.OPEN else shutoff)


@dataclass(frozen=True)
class PumpTest:
    """A fixed-speed pump's status rule applied once (``_update_controls``): its status before
    and after, and the head gain EGL_d − EGL_s (m) and flow (m³/s) the rule saw."""

    old: Status
    new: Status
    gain: float
    q: float


def flow_pump_status(
    status: Status,
    gain: float,
    q: float,
    q_set: float,
    head_low: float,
    head_max: float,
    shutoff_min: float,
    shutoff_max: float,
) -> Status:
    """Speed-controlled pump with a flow setpoint (CLAUDE.md D11), gain = EGL_d − EGL_s,
    head_low / head_max = F(s_lo, Q_set) / F(s_max, Q_set), shutoff_min / shutoff_max =
    F(s_min, 0) / F(s_max, 0) with F(s, Q) = s² H₀(Q/s) and s_lo = max(s_min, Q_set/x_mono)
    (``pumps.bracket_low``). F(·, Q_set) rises strictly on [s_lo, s_max], so every head in
    [F_lo, F_max] is held by one speed there. F_lo = F(s_min, Q_set) unless Q_set/s_min is
    beyond x_mono; then F falls on [s_min, s_lo], where head falls as speed rises, which no
    stable flow controller holds, and F_lo is the least head the pump gives at Q_set on the
    stretch it can regulate on. The first test that holds wins::

        ACTIVE:    A1 OPEN if gain > F_max + Htol (the setpoint needs more than s_max)
                   A2 MIN_SPEED if gain < F_lo − Htol (no speed in [s_lo, s_max] holds it)
                   A3 otherwise ACTIVE
        OPEN:      X1 ACTIVE once Q >= Q_set (EPANET 2.2 fcvstatus: XFCV -> ACTIVE)
                   X2 otherwise ``pump_status`` at s_max (EPANET 2.2 pumpstatus)
        MIN_SPEED: N1 ACTIVE once Q <= Q_set
                   N2 otherwise ``pump_status`` at s_min: CLOSED stays CLOSED, OPEN -> MIN_SPEED
        CLOSED:    C1 ``pump_status`` at s_max: OPEN once gain <= F(s_max, 0)

    A0 (an ACTIVE pump whose flow the network cannot take or supply, ``GgaResult.
    starved_links``, goes OPEN: a flow controller that sees no flow runs to maximum speed) is
    applied where the starved links are known (``_update_controls``)."""
    if status is Status.ACTIVE:
        if gain > head_max + HTOL:
            return Status.OPEN
        if gain < head_low - HTOL:
            return Status.MIN_SPEED
        return Status.ACTIVE
    if status is Status.OPEN:
        if q >= q_set:
            return Status.ACTIVE
        return pump_status(Status.OPEN, gain, q, shutoff_max)
    if status is Status.MIN_SPEED:
        if q <= q_set:
            return Status.ACTIVE
        if pump_status(Status.OPEN, gain, q, shutoff_min) is Status.CLOSED:
            return Status.CLOSED
        return Status.MIN_SPEED
    return pump_status(Status.CLOSED, gain, q, shutoff_max)


def controlled_pump_status(
    status: Status, gain: float, q: float, control: PumpControlData
) -> Status:
    """``flow_pump_status`` with a pump's control data."""
    return flow_pump_status(
        status,
        gain,
        q,
        control.setpoint,
        control.head_at_low,
        control.head_at_max,
        control.shutoff_min,
        control.shutoff_max,
    )


def prv_status(status: Status, h1: float, h2: float, hset: float, hml: float, q: float) -> Status:
    """PRV: EPANET 2.2 prvstatus (hydstatus.c:242-299); hml = fully open loss at Q::

    ACTIVE: CLOSED if Q < −Qtol; OPEN if H1 − hml < Hset − Htol
    OPEN:   CLOSED if Q < −Qtol; ACTIVE if H2 >= Hset + Htol
    CLOSED: ACTIVE if H1 >= Hset + Htol and H2 < Hset − Htol;
            OPEN if H1 < Hset − Htol and H1 > H2 + Htol
    """
    if status is Status.ACTIVE:
        if q < -QTOL:
            return Status.CLOSED
        if h1 - hml < hset - HTOL:
            return Status.OPEN
        return Status.ACTIVE
    if status is Status.OPEN:
        if q < -QTOL:
            return Status.CLOSED
        if h2 >= hset + HTOL:
            return Status.ACTIVE
        return Status.OPEN
    if h1 >= hset + HTOL and h2 < hset - HTOL:
        return Status.ACTIVE
    if h1 < hset - HTOL and h1 > h2 + HTOL:
        return Status.OPEN
    return Status.CLOSED


def psv_status(status: Status, h1: float, h2: float, hset: float, hml: float, q: float) -> Status:
    """PSV: EPANET 2.2 psvstatus (hydstatus.c:302-359)::

    ACTIVE: CLOSED if Q < −Qtol; OPEN if H2 + hml > Hset + Htol
    OPEN:   CLOSED if Q < −Qtol; ACTIVE if H1 < Hset − Htol
    CLOSED: OPEN if H2 > Hset + Htol and H1 > H2 + Htol;
            ACTIVE if H1 >= Hset + Htol and H1 > H2 + Htol
    """
    if status is Status.ACTIVE:
        if q < -QTOL:
            return Status.CLOSED
        if h2 + hml > hset + HTOL:
            return Status.OPEN
        return Status.ACTIVE
    if status is Status.OPEN:
        if q < -QTOL:
            return Status.CLOSED
        if h1 < hset - HTOL:
            return Status.ACTIVE
        return Status.OPEN
    if h2 > hset + HTOL and h1 > h2 + HTOL:
        return Status.OPEN
    if h1 >= hset + HTOL and h1 > h2 + HTOL:
        return Status.ACTIVE
    return Status.CLOSED


def fcv_status(
    status: Status, h1: float, h2: float, q: float, q_set: float, hml: float = 0.0
) -> Status:
    """FCV: EPANET 2.2 fcvstatus (hydstatus.c:362-398), with EPANET's XFCV as OPEN, and two
    departures. Reverse flow closes the valve (design §12: an FCV is "closed (reverse)"),
    where EPANET's XFCV would pass it. And an active valve opens once the head across it is
    below its fully open loss at the setpoint, hml = K_open Q_set²/(2gA²) (as prvstatus and
    psvstatus test H1 − hml and H2 + hml), where EPANET tests H1 − H2 < −Htol: a valve with a
    loss when fully open (``resistance``, design §2.3) cannot pass Q_set on less head than
    that loss, and EPANET's rule would report it throttling with a K below its fully open K::

        ACTIVE: OPEN if H1 − H2 < hml − Htol (it cannot pass Q_set even fully open)
        OPEN:   CLOSED if Q < −Qtol; ACTIVE once Q >= Q_set
        CLOSED: OPEN if H1 − H2 > Htol (forward head across the closed valve)

    hml = 0 for an ideal valve (no resistance given) gives EPANET's rule. A valve closed
    because its supply or outlet side has no fixed head (``GgaResult.starved_links``) re-opens
    the same way once both heads are known.
    """
    if status is Status.ACTIVE:
        return Status.OPEN if h1 - h2 < hml - HTOL else Status.ACTIVE
    if status is Status.OPEN:
        if q < -QTOL:
            return Status.CLOSED
        return Status.ACTIVE if q >= q_set else Status.OPEN
    return Status.OPEN if h1 - h2 > HTOL else Status.CLOSED


# --------------------------------------------------------------------------- elements


@dataclass
class Control:
    """A status-driven element (pump or valve) and its current status."""

    component_id: str
    kind: ControlKind
    link: int
    status: Status
    fixed: bool
    """Set by the user; the rules never change it."""


def initial_controls(
    built: BuiltNetwork,
    forced: Mapping[str, float] | None = None,
    *,
    open_valves: bool = False,
    held_open: Collection[str] = (),
) -> dict[str, Control]:
    """Initial statuses. A pump in ``forced`` (a system-curve solve) is fixed: its link carries
    the forced flow (``link_states``) whatever its status. A speed-controlled pump that is on
    starts ACTIVE, as active control valves do; with ``open_valves`` the control valves start
    OPEN instead, the state EPANET 2.2's badvalve gives a valve it takes out of its active
    state (hydsolver.c:215-265, ``_open_bad_valves``), and the rules then re-activate those
    that can hold their setpoints (a system-curve point's last start, ``system_curve``). A
    control valve in ``held_open`` is fixed OPEN, as 'failed_open' holds it (a system-curve
    point at an FCV's switch, ``system_curve``)."""
    controls: dict[str, Control] = {}
    for cid, pump in built.pumps.items():
        off = pump.component.status == "off"
        if forced is not None and cid in forced:
            controls[cid] = Control(cid, "pump", pump.link_index, Status.OPEN, True)
            continue
        on = Status.ACTIVE if pump.control is not None else Status.OPEN
        controls[cid] = Control(cid, "pump", pump.link_index, Status.CLOSED if off else on, off)
    for cid, data in built.valves.items():
        valve = data.component
        if isinstance(valve, IsolationValve):
            closed = valve.status == "isolated"
            controls[cid] = Control(
                cid, "isolation", data.link_index, Status.CLOSED if closed else Status.OPEN, True
            )
        elif isinstance(valve, CheckValve):
            # An active one whose cracking head is not a finite number starts closed: no head
            # can exceed it, so its rule never opens it (``cracking_head_overflows``).
            closed = valve.status == "locked_closed" or cracking_head_overflows(data)
            status = Status.CLOSED if closed else Status.OPEN
            controls[cid] = Control(cid, "check", data.link_index, status, valve.status != "active")
        elif isinstance(valve, ReliefValve):
            # Closed, its normal state (decision 11): started open, a pump deadheaded behind a
            # valve set above its shutoff closes with it and its discharge has no pressure (D9's
            # zero-flow multiplicity). A system-curve point (``forced``) starts an active one
            # open, as a check valve: there the pump is a fixed flow, which a closed relief
            # valve in its only way out would leave starved (no rule re-opens it), and at zero
            # flow it sits at its switch, H_sys(0) = h_set plus the static terms (proposal
            # pressure-relief-valve.md §3.5).
            locked = valve.status == "locked_closed"
            start = Status.CLOSED if locked or forced is None else Status.OPEN
            controls[cid] = Control(cid, "relief", data.link_index, start, locked)
        else:
            assert isinstance(valve, ControlValve)
            if cid in held_open:
                controls[cid] = Control(cid, valve.valve_type, data.link_index, Status.OPEN, True)
                continue
            status = {
                "active": Status.OPEN if open_valves else Status.ACTIVE,
                "failed_open": Status.OPEN,
                "failed_closed": Status.CLOSED,
            }[valve.status]
            controls[cid] = Control(
                cid, valve.valve_type, data.link_index, status, valve.status != "active"
            )
    return controls


def active_state(built: BuiltNetwork, data: ValveData) -> LinkState:
    """The fixed mode of an active control valve (design §5.3)."""
    valve = data.component
    assert isinstance(valve, ControlValve)
    if valve.valve_type == "fcv":
        return LinkState(LinkMode.FIXED_FLOW, valve.setpoint)
    rho_g = built.fluid.density * built.g
    held = data.outlet if valve.valve_type == "prv" else data.inlet
    pipe = data.outlet_pipe if valve.valve_type == "prv" else data.inlet_pipe
    z = built.network.nodes[built.network.node_index[held]].elevation
    return LinkState(
        LinkMode.FIXED_DOWNSTREAM_HEAD
        if valve.valve_type == "prv"
        else LinkMode.FIXED_UPSTREAM_HEAD,
        z + valve.setpoint / rho_g,
        reference_link=pipe.link_index,
        coefficient=pipe.velocity_head_coefficient(built.g),
    )


def link_states(
    built: BuiltNetwork,
    controls: dict[str, Control],
    branches: "dict[str, BranchTracker] | None" = None,
    forced: Mapping[str, float] | None = None,
    forced_links: Mapping[int, float] | None = None,
) -> list[LinkState]:
    """Link modes for the next inner solve. ``forced``: pump id -> flow, m³/s; that pump's
    link is a FIXED_FLOW link (a system-curve solve, design §13). ``forced_links``: link index
    -> flow, m³/s, for links that are no element's (a pump station's virtual link from its inlet
    to its outlet, CLAUDE.md D21), FIXED_FLOW likewise. A speed-controlled pump holding its
    setpoint is a FIXED_FLOW link too; at its minimum speed it is a NORMAL link with the
    minimum-speed law in place of its own (CLAUDE.md D11)."""
    states = [NORMAL for _ in built.network.links]
    for control in controls.values():
        if control.status is Status.CLOSED:
            states[control.link] = CLOSED
        elif control.kind == "pump" and control.status in (Status.ACTIVE, Status.MIN_SPEED):
            pump_control = built.pumps[control.component_id].control
            assert pump_control is not None  # only a speed-controlled pump takes these
            states[control.link] = (
                LinkState(LinkMode.FIXED_FLOW, pump_control.setpoint)
                if control.status is Status.ACTIVE
                else LinkState(LinkMode.NORMAL, law=pump_control.min_law)
            )
        elif control.status is Status.ACTIVE:
            states[control.link] = active_state(built, built.valves[control.component_id])
    for tracker in (branches or {}).values():
        if tracker.dead_leg is not None:
            states[tracker.geometry.legs[tracker.dead_leg]] = CLOSED
    for pump_id, flow in (forced or {}).items():
        states[built.pumps[pump_id].link_index] = LinkState(LinkMode.FIXED_FLOW, flow)
    for index, flow in (forced_links or {}).items():
        states[index] = LinkState(LinkMode.FIXED_FLOW, flow)
    for link in built.held_closed:  # a pump station solved alone (``BuiltNetwork.held_closed``)
        states[link] = CLOSED
    return states


def open_loss(data: ValveData, q: float) -> float:
    """hml: the fully open valve's loss K Q²/(2 g A²) at flow Q (0 for an ideal valve)."""
    return abs(data.law.loss(q)) if isinstance(data.law, ValveLaw) else 0.0


def setpoint_head(built: BuiltNetwork, data: ValveData, flows: FloatArray) -> float:
    """H_set for a PRV or PSV at the given flows (static setpoint + port velocity head)."""
    return active_state(built, data).head(flows)


def _update_controls(
    built: BuiltNetwork,
    result: GgaResult,
    controls: dict[str, Control],
    states: list[LinkState],
    avoid: Callable[[dict[str, Status]], bool] | None = None,
    branches: "dict[str, BranchTracker] | None" = None,
    held_pumps: Collection[str] = (),
    record: dict[str, PumpTest] | None = None,
    tied: Collection[str] = (),
    bridges: BridgeSteps | None = None,
) -> list[str]:
    """Apply the status rules (design §5.1-5.3); the ids of the elements that changed.
    ``branches``: the Crane branches, whose held legs bound the free-level sections their ports
    lie in (``_border_constraints``). ``held_pumps``: fixed-speed pumps held running above
    their shutoff head, which follow ``held_pump_status`` (``_no_fixed_point``). ``record``
    collects each fixed-speed pump's test where its own rule is applied (``PumpTest``).
    ``tied``: fixed-speed pumps re-opened at the closed tie (``_outer_loop``, the third trigger),
    whose rule re-opens them closed at a head within the closed tie's band of their shutoff head
    (``at_closed_tie``), as at or below it (``_closed_tie_rule``): the tie the trigger decided
    stays decided for the rest of the run (the review of slice A, CORRECTNESS-1: where the inputs'
    doubles put the static head a few ulp above the shutoff head, the rule closed the pump again
    at its crossing and its closed state then held at the same gain).
    ``bridges``: the record of a run taking bridge steps, in which each rule applied with its
    element's heads is checked against their round-off (``_note_unresolved``): the rule that
    decides the element's status, so for a closed pump in ``tied`` its rule with the tie decided,
    not its own rule, which at a typed or exact tie is decided within that round-off by
    construction (the merge review of slices A and C, finding 1; ``_closed_tie_rule`` gives the
    exact criterion). Any other closed fixed-speed pump on a curve that rises at zero flow is
    checked by its own rule, which decides its status, and where that rule is decided within the
    round-off and its rule with the tie decided is not, so that the heads put it at its closed tie
    whichever way it went, the record is made as a closed tie's (``gga.BridgeSteps.at_tie``),
    which the run withdraws where it ends with the pump running from its search's crossing
    (``_settle_ties``; the review of the merge review's fixes, F1 and F2).

    Sections whose level is free (``closed_off_sections``) have exact head differences inside:
    a closed-off section's zero-flow heads, a floating section's solved heads (on an arbitrary
    level). A pump, check valve or FCV with both ports in one such section follows its rules
    with those heads (the rules test head differences and flows only): a pump held at no flow
    inside a closed-off loop, with no head across it there, re-opens. A PRV or PSV there
    compares a head with its setpoint, so its rule depends on the section's level X: it closes
    on reverse flow (no level needed), and otherwise the PRVs and PSVs inside sections or
    closed between two of them keep their states if one set of levels holds them all, with the
    closed elements around the sections staying closed; if none does, the fewest of these
    valves and closed elements take the states their rules give at levels that hold the others
    (``_level_changes``). EPANET 2.2 fixes such levels through the 1/CBIG conductance of its
    closed links instead.

    An element between such a section and any other head keeps its state here (a closed-off
    side has no head, NaN, for the rules); ``zero_flow_openings`` re-tests it if it is closed,
    against every level the section can take. An element with a port in a disconnected section
    (``GgaResult.disconnected_sections``: assigned flows with no fixed head) keeps its state
    too; ``disconnected_openings`` re-opens it if it is closed and its rule opens it as that
    section's level runs away."""
    net = built.network
    heads, flows = result.heads, result.flows
    starved = set(result.starved_links)
    section, shift = (
        closed_off_sections(built, result, states)
        if result.isolated_nodes or result.floating_sections
        else ({}, {})
    )
    cut_off = {v for nodes in result.disconnected_sections for v in nodes}

    def head(key: str) -> float:
        """The head the rules see: a section's shift (exact differences inside it)."""
        v = net.node_index[key]
        return shift[v] if v in section else float(heads[v])

    closed_before = {
        cid for cid, c in controls.items() if c.status is Status.CLOSED and not c.fixed
    }
    border = {cid: controls[cid] for cid in closed_before if controls[cid].link not in starved}
    levelled: list[Control] = []
    changed: list[str] = []
    for control in controls.values():
        if control.fixed:
            continue
        old = control.status
        link = net.links[control.link]
        a, b = section.get(link.start), section.get(link.end)
        if control.link in starved:
            # A0 for a speed-controlled pump: no flow reaches its controller, which runs to
            # maximum speed (CLAUDE.md D11); a control valve closes.
            control.status = Status.OPEN if control.kind == "pump" else Status.CLOSED
        elif link.start in cut_off or link.end in cut_off:
            pass  # beside a disconnected section, which has no head (``disconnected_openings``)
        elif (a is not None or b is not None) and (a != b or control.kind in ("prv", "psv")):
            if a == b and old is not Status.CLOSED and float(flows[control.link]) < -QTOL:
                control.status = Status.CLOSED  # the reverse-flow rule needs no level
            elif (
                control.kind in ("prv", "psv")
                and a is not None
                and b is not None
                and old is not Status.ACTIVE
            ):
                levelled.append(control)
        elif control.kind == "pump":
            pump = built.pumps[control.component_id]
            h_d, h_s = head(pump.discharge), head(pump.suction)
            gain = h_d - h_s
            q = float(flows[control.link])
            if pump.control is None:
                s = pump.component.speed
                shutoff = pump.curve.shutoff_head(s)
                peak = pump.curve.highest_point(s) if control.component_id in held_pumps else None
                pump_rule = partial(
                    _fixed_speed_rule, old, q, shutoff, None if peak is None else peak.head
                )
                tie_rule = None
                if old is Status.CLOSED and control.component_id in tied:
                    pump_rule = partial(_closed_tie_rule, pump_rule, shutoff)  # ``tied``
                elif (
                    old is Status.CLOSED
                    and bridges is not None
                    and bridges.take
                    and _rises_at_zero_flow(built, control.component_id)
                ):
                    tie_rule = partial(_closed_tie_rule, pump_rule, shutoff)  # a closed tie's
                control.status = pump_rule(h_d, h_s)
                _note_unresolved(bridges, control, h_d, h_s, pump_rule, tie_rule)
                if record is not None:
                    record[control.component_id] = PumpTest(old, control.status, gain, q)
            else:
                pump_rule = partial(_speed_controlled_rule, old, q, pump.control)
                control.status = pump_rule(h_d, h_s)
                _note_unresolved(bridges, control, h_d, h_s, pump_rule)
        else:
            data = built.valves[control.component_id]
            h1 = head(data.inlet)
            h2 = head(data.outlet)
            q = float(flows[control.link])
            if control.kind in ONE_WAY:
                valve_rule = partial(_one_way_rule, old, q, data.cracking_head)
            elif control.kind == "fcv":
                valve = data.component
                assert isinstance(valve, ControlValve)
                valve_rule = partial(
                    _fcv_rule, old, q, valve.setpoint, open_loss(data, valve.setpoint)
                )
            else:
                valve_rule = partial(
                    _held_rule,
                    prv_status if control.kind == "prv" else psv_status,
                    old,
                    setpoint_head(built, data, flows),
                    open_loss(data, q),
                    q,
                )
            control.status = valve_rule(h1, h2)
            _note_unresolved(bridges, control, h1, h2, valve_rule)
        if control.status is not old:
            changed.append(control.component_id)
    if levelled:
        for cid, status in _level_changes(
            built, result, border, levelled, section, shift, avoid, branches
        ).items():
            controls[cid].status = status
            changed.append(cid)
    still_closed = {
        cid: controls[cid]
        for cid in closed_before
        if controls[cid].status is Status.CLOSED and controls[cid].link not in starved
    }
    for cid in zero_flow_openings(built, result, still_closed, states, branches):
        controls[cid].status = Status.OPEN
        changed.append(cid)
    if cut_off:
        closed = {cid: c for cid, c in still_closed.items() if c.status is Status.CLOSED}
        for cid, status in disconnected_openings(built, result, closed, avoid).items():
            controls[cid].status = status
            changed.append(cid)
    return changed


def _fixed_speed_rule(
    old: Status, q: float, shutoff: float, peak: float | None, h_d: float, h_s: float
) -> Status:
    """A fixed-speed pump's rule at the heads of its discharge and suction (``pump_status``, or
    ``held_pump_status`` with its curve's highest point ``peak`` where it is held running)."""
    gain = h_d - h_s
    if peak is None:
        return pump_status(old, gain, q, shutoff)
    return held_pump_status(old, gain, q, shutoff, peak)


def _speed_controlled_rule(
    old: Status, q: float, control: PumpControlData, h_d: float, h_s: float
) -> Status:
    """A speed-controlled pump's rule at the heads of its discharge and suction."""
    return controlled_pump_status(old, h_d - h_s, q, control)


def _one_way_rule(old: Status, q: float, cracking_head: float, h1: float, h2: float) -> Status:
    """A check or relief valve's rule at the heads of its inlet and outlet."""
    return check_valve_status(old, h1 - h2, q, cracking_head)


def _fcv_rule(old: Status, q: float, q_set: float, hml: float, h1: float, h2: float) -> Status:
    """An FCV's rule at the heads of its inlet and outlet."""
    return fcv_status(old, h1, h2, q, q_set, hml)


def _held_rule(
    rule: Callable[[Status, float, float, float, float, float], Status],
    old: Status,
    hset: float,
    hml: float,
    q: float,
    h1: float,
    h2: float,
) -> Status:
    """A PRV's or PSV's rule (``prv_status``, ``psv_status``) at the heads of its inlet and
    outlet."""
    return rule(old, h1, h2, hset, hml, q)


def _closed_tie_rule(
    rule: Callable[[float, float], Status], shutoff: float, h_d: float, h_s: float
) -> Status:
    """A closed fixed-speed pump's rule with the closed tie decided (``_update_controls``'
    ``tied``; proposal solver-limits.md §4 T3): its own ``rule`` (``pump_status``: CLOSED → OPEN
    if EGL_d − EGL_s ≤ s²H₀(0)), re-opened where the head across it lies within the closed tie's
    band of its shutoff head (``at_closed_tie``). This is the rule that decides the status of a
    pump re-opened at the closed tie for the rest of its run, so it is the rule the round-off
    check of a run taking bridge steps reads for it (``_note_unresolved``; the merge review of
    slices A and C, finding 1). For any other closed pump on a curve rising at zero flow the check
    reads its own rule, which decides its status, and this one beside it: where the own rule is
    decided within the round-off and this one is not, the heads put the pump at its closed tie
    whichever way its own rule went, and its search decides the tie (``_settle_ties``; the review
    of the merge review's fixes, F1 and F2).

    With S = s²H₀(0) (``shutoff``), b = closed_tie_band(S) and g = EGL_d − EGL_s as the doubles
    give it, it is OPEN where g ≤ S + b (g ≤ S by its own rule, S < g ≤ S + b by the band:
    |g − S| ≤ b) and CLOSED where g > S + b (or g is NaN): one edge, S + b, where the own rule's
    edge S lies inside its OPEN side. So the check, which moves each head by
    r = 4ε max(|EGL_d|, |EGL_s|) and asks whether the result changes, records such a pump exactly
    where a moved gain, fl(fl(EGL_d ± r) − EGL_s) or fl(EGL_d − fl(EGL_s ∓ r)), lies on the other
    side of S + b than g: decided OPEN, where g + r (as the doubles give it) passes S + b, that
    is where r exceeds the band's margin above the gain, S + b − g, about; decided CLOSED, where
    g − r reaches S + b or below. Where r is not smaller than b (heads above about 1.1e6 m at a
    shutoff head below 2²⁰ m, so beyond a nearly closed valve), every gain the band holds above
    S is within r of its edge and is recorded; at t_7_1's typed tie, g one ulp above S = 19.7 m
    and r = 4ε × 25.411 m = 2.26e-14 m, the edge lies 1e-9 m away and nothing is recorded, where
    its own rule, whose edge S lies one ulp away, was (the merge review's tie_connected.py,
    whose run again, converged, then did not stand)."""
    if at_closed_tie(h_d - h_s, shutoff):
        return Status.OPEN
    return rule(h_d, h_s)


def _decided_within_roundoff(
    h1: float, h2: float, rule: Callable[[float, float], Status]
) -> float | None:
    """r = ENERGY_ROUNDOFF × max(|h1|, |h2|) where ``rule``'s result at the heads (h1, h2)
    changes with either of them moved by r (``_note_unresolved``); None where it does not."""
    r = ENERGY_ROUNDOFF * max(abs(h1), abs(h2))
    decided = rule(h1, h2)
    moved = ((h1 - r, h2), (h1 + r, h2), (h1, h2 - r), (h1, h2 + r))
    return r if any(rule(a, b) is not decided for a, b in moved) else None


def _note_unresolved(
    bridges: BridgeSteps | None,
    control: Control,
    h1: float,
    h2: float,
    rule: Callable[[float, float], Status],
    tie: Callable[[float, float], Status] | None = None,
) -> None:
    """In a run taking bridge steps, record a status rule decided within the round-off of the
    EGLs at its element's ends (``gga.BridgeSteps.unresolved``; the slice's review, F1 and F2):
    its result, ``rule`` at the heads (h1, h2) it reads, changes with either of them moved by
    r = ENERGY_ROUNDOFF × max(|h1|, |h2|), the energy stop test's round-off term there
    (``gga.energy_tolerances``), which is all the solve determines a head, or the difference of
    two across a link, to (``_decided_within_roundoff``). Beyond a nearly closed valve the EGLs
    reach 1e16 m and more, where r is metres to hundreds of metres: a check valve's head
    difference, a few metres of loss and a cracking head of 0.1 m, is lost in them, and its rule
    reads 0 m across it and closes it, though the steady state has it open (the review's loop,
    EGLs of −4.4e17 m, r about 390 m). Such a decision decides nothing, and an answer that rests
    on it does not stand (``_bridge_rerun``). ``rule`` is the rule that decides the element's
    status: for a pump at the closed tie, its rule with the tie decided (``_closed_tie_rule``).
    ``tie``: for any other closed fixed-speed pump on a curve that rises at zero flow, that rule
    with the tie decided; where ``rule`` is decided within r and ``tie`` is not, the head across
    the pump lies within the closed tie's band about its shutoff head with either head moved by r,
    on one side of its shutoff head or the other, and so the pump is at its closed tie whichever
    way its own rule went (re-opened, it is retried and searched, T1; kept closed, the closed
    tie's trigger searches it, T3): the record is made as a closed tie's
    (``gga.BridgeSteps.at_tie``), which its run withdraws where it ends converged with the pump
    running from the crossing its search found, and keeps otherwise (``_settle_ties``; the review
    of the merge review's fixes, F1 and F2). The first such decision of each element is kept, but
    a closed tie's record is not withdrawn where a later decision of its element was made within
    r not as one. Nothing is recorded in any other run, so every solve that converges without
    bridge steps is unchanged, nor by the search's solves at fixed flows or a held pump's closed
    trial, which keep records of their own (``_first_running_point``, the merge review of slices A
    and C, finding 2; ``_closed_state_holds``, method 1.6.8)."""
    if bridges is None or not bridges.take:
        return
    cid = control.component_id
    recorded = any(u.element_id == cid for u in bridges.unresolved)
    if recorded and cid not in bridges.at_tie:
        return  # the first such decision of each element is kept
    r = _decided_within_roundoff(h1, h2, rule)
    if r is None:
        return
    at_tie = tie is not None and _decided_within_roundoff(h1, h2, tie) is None
    if recorded:
        if not at_tie:
            bridges.at_tie.discard(cid)  # decided within r otherwise too: not withdrawn
        return
    bridges.unresolved.append(UnresolvedRule(cid, KIND_NAMES[control.kind], r))
    if at_tie:
        bridges.at_tie.add(cid)


def _settle_ties(
    bridges: BridgeSteps | None,
    converged: bool,
    controls: Mapping[str, Control],
    closed_ties: Collection[str],
    searched: Mapping[str, "FirstRunningPoint | None"],
) -> None:
    """At the end of a run of the outer loop taking bridge steps (``_outer_loop``), settle the
    records made as a closed tie's (``gga.BridgeSteps.at_tie``, ``_note_unresolved``): each is
    withdrawn where the run converged with its pump open (running, or held at its crossing) and
    a search in that run found its crossing, at a retry or at zero flow (``searched``, T1 and T2)
    or at the closed tie (``closed_ties``, T3). Whether the open state the run ended in still
    started from that crossing, where the pump closed and re-opened after its search, is not
    checked: the plugged families converged within D6 of the line alone. Its own rule's decision
    at the tie, within round-off, then decided only which of slice A's ways led to that search:
    re-opened, it is retried (T1), and kept closed, the closed tie's trigger re-opens it at a
    convergence (T3), each from the crossing of its own head balance at the scanned flows
    (proposal solver-limits.md §4); a pump searched before in a run gets the same crossing again.
    Every other is kept, a rule decided within round-off like any other (``_bridge_rerun``): a run
    that did not converge, or one where the pump ended closed, or open with no search behind it,
    as a hold of 1.6.6's (``_no_fixed_point``) that can end on a later root than the search's
    crossing (A-4; the prover's P2, the drooping line at an exact tie). Measured (the review of
    the merge review's fixes): t_7_1 tested closed at its typed tie while another line's pump was
    retried, then re-opened at the closed tie (F1); typed ties of t_7_1 one ulp below and at its
    shutoff head, whose own rule re-opened the pump, retried and searched, with either OpenBLAS
    kernel (F2); exact ties retried and searched (rl_110 and the two-maxima line at speed 0.8,
    the prover's P1): each run again converged and now stands. Kept: typed ties one ulp above
    whose pump, its first closed test one ulp low with SkylakeX's kernels, was retried and
    searched and then closed again at its tie, where the closed tie's trigger does not re-open a
    pump searched before in its run (7 of 200 typed ties), its pass converged at no flow."""
    if bridges is None or not bridges.at_tie:
        return
    if converged:
        decided = {
            cid
            for cid in bridges.at_tie
            if controls[cid].status is Status.OPEN
            and (cid in closed_ties or searched.get(cid) is not None)
        }
        bridges.unresolved[:] = [u for u in bridges.unresolved if u.element_id not in decided]
    bridges.at_tie.clear()


def _runaway_status(
    built: BuiltNetwork, control: Control, h1: float, h2: float, flows: FloatArray
) -> Status:
    """The status a closed element's rule gives it with one port's head at ±inf (the level of a
    disconnected section running away) and the other at its solved head (``h1``: start node,
    ``h2``: end node). A pump's, check valve's or FCV's rule then depends on the sign of the
    difference alone, so an unknown other head (NaN) is taken as any finite value; a PRV's or
    PSV's compares it with the setpoint, so with an unknown other head the valve is taken to
    open whenever its flow could run toward the section (its rules decide in the next solve)."""
    if control.kind in ("pump", *ONE_WAY, "fcv"):
        h1, h2 = (0.0 if math.isnan(h) else h for h in (h1, h2))
    if control.kind == "pump":
        pump = built.pumps[control.component_id]
        if pump.control is not None:
            return controlled_pump_status(Status.CLOSED, h2 - h1, 0.0, pump.control)
        return pump_status(
            Status.CLOSED, h2 - h1, 0.0, pump.curve.shutoff_head(pump.component.speed)
        )
    data = built.valves[control.component_id]
    if control.kind in ONE_WAY:
        return check_valve_status(Status.CLOSED, h1 - h2, 0.0, data.cracking_head)
    if control.kind == "fcv":
        valve = data.component
        assert isinstance(valve, ControlValve)
        return fcv_status(Status.CLOSED, h1, h2, 0.0, valve.setpoint)
    if math.isnan(h1) or math.isnan(h2):
        forward = h1 == math.inf or h2 == -math.inf  # a supply at the inlet, a demand beyond
        return Status.OPEN if forward else Status.CLOSED
    rule = prv_status if control.kind == "prv" else psv_status
    return rule(Status.CLOSED, h1, h2, setpoint_head(built, data, flows), 0.0, 0.0)


def _runaway_levels(built: BuiltNetwork, sections: Sequence[Sequence[int]]) -> dict[int, float]:
    """Node -> the level its disconnected section runs away to (``GgaResult.
    disconnected_sections``, TSD §5.4 "Disconnected sections"): −inf with a net demand (its
    level falls without bound), +inf with a net supply."""
    level: dict[int, float] = {}
    for nodes in sections:
        total = math.fsum(built.network.nodes[v].demand for v in nodes)
        for v in nodes:
            level[v] = -math.inf if total > 0.0 else math.inf
    return level


def disconnected_openings(
    built: BuiltNetwork,
    result: GgaResult,
    closed: dict[str, Control],
    avoid: Callable[[dict[str, Status]], bool] | None = None,
) -> dict[str, Status]:
    """Closed elements bordering a disconnected section (``GgaResult.disconnected_sections``:
    assigned flows that do not sum to zero where no fixed head reaches) that are re-opened, with
    the status their rule gives them (``_runaway_status``).

    Such a section has no steady state: with a net demand its level falls without bound, with a
    net supply it rises (EPANET 2.2 keeps a 1/CBIG conductance across closed links, through
    which its cut-off heads do just that, and its rules then open the links). Each closed element
    with one port in the section is tested at that level: a pump, check valve or FCV opens when
    the section is on the side the flow would run to (a demand beyond its outlet, a supply at
    its inlet), never against its one-way rule. All the elements that open are re-opened
    together, unless ``avoid`` rejects that state (already solved), then each alone; {} when
    every one leads to a state already solved."""
    if not closed or not result.disconnected_sections:
        return {}
    net = built.network
    level = _runaway_levels(built, result.disconnected_sections)
    opening: dict[str, Status] = {}
    for cid, control in sorted(closed.items()):
        link = net.links[control.link]
        if (link.start in level) == (link.end in level):
            continue  # not on a border of a disconnected section
        h1, h2 = (level.get(v, float(result.heads[v])) for v in (link.start, link.end))
        status = _runaway_status(built, control, h1, h2, result.flows)
        if status is not Status.CLOSED:
            opening[cid] = status
    if not opening or avoid is None or not avoid(opening):
        return opening
    for cid, status in opening.items():
        if not avoid({cid: status}):
            return {cid: status}
    return {}


# --------------------------------------------------------------------------- closed-off sections

ZERO_FLOW_TOL = 1.0e-9
"""m. Slack of the zero-flow feasibility test (``zero_flow_openings``): a cycle of the
constraints must be negative by more than this (rounding of the heads it adds up)."""


def closed_off_sections(
    built: BuiltNetwork, result: GgaResult, states: list[LinkState]
) -> tuple[dict[int, int], dict[int, float]]:
    """Sections of a solve whose level is free: section index and head shift of every node in
    one, H_node = X_section + shift_node.

    A closed-off (isolated) section is a set of isolated nodes joined by links in their normal
    law; at zero flow each such link drops its law's h(0) (0 for a pipe or a branch leg,
    −s²H₀(0) across a running pump, the cracking head across an open check valve), taken along
    a spanning tree. A floating section (``GgaResult.floating_sections``) carries flow; its
    shifts are its solved heads, which are exact differences on an arbitrary level.

    Assigned flows (TSD §4.8) change neither: a part with a nonzero assigned flow is never
    isolated (it cannot sit at zero flow), and is floating only if its assigned flows sum to
    zero, its solved heads then including them; otherwise it is disconnected, in neither list.
    """
    net = built.network
    isolated = set(result.isolated_nodes)
    zeros = np.zeros(len(net.links))
    adjacency: dict[int, list[tuple[int, float]]] = {v: [] for v in isolated}
    for link, state in zip(net.links, states, strict=True):
        if state.mode is not LinkMode.NORMAL:
            continue
        if link.start not in isolated or link.end not in isolated:
            continue
        law = law_of(link, state)
        h0 = law.head(zeros) if isinstance(law, HeadOffsetLaw) else law.evaluate(0.0)[0]
        adjacency[link.start].append((link.end, -h0))  # H_end = H_start − h(0)
        adjacency[link.end].append((link.start, h0))
    section: dict[int, int] = {}
    shift: dict[int, float] = {}
    count = 0
    for root in sorted(isolated):
        if root in section:
            continue
        index, count = count, count + 1
        section[root], shift[root] = index, 0.0
        stack = [root]
        while stack:
            u = stack.pop()
            for v, step in adjacency[u]:
                if v not in section:
                    section[v], shift[v] = index, shift[u] + step
                    stack.append(v)
    for nodes in result.floating_sections:
        index, count = count, count + 1
        for v in nodes:
            section[v], shift[v] = index, float(result.heads[v])
    return section, shift


def _negative_cycle(n: int, edges: list[tuple[int, int, float, str]]) -> list[str]:
    """Labels of the edges on a negative cycle of the constraint graph, [] if none.

    Edge (u, v, w): x_v − x_u <= w. Bellman–Ford from a virtual source joined to every
    variable (all distances start at 0); a relaxation in round n leaves a vertex whose
    predecessor chain, followed n times, lands on a negative cycle."""
    dist = [0.0] * n
    pred: list[tuple[int, int] | None] = [None] * n  # (from vertex, edge index)
    last = -1
    for _ in range(n):
        last = -1
        for i, (u, v, w, _label) in enumerate(edges):
            if dist[u] + w < dist[v] - ZERO_FLOW_TOL:
                dist[v] = dist[u] + w
                pred[v] = (u, i)
                last = v
        if last < 0:
            return []
    v = last
    for _ in range(n):
        step = pred[v]
        if step is None:
            return []
        v = step[0]
    labels: list[str] = []
    u = v
    while True:
        step = pred[u]
        if step is None:
            return []
        labels.append(edges[step[1]][3])
        u = step[0]
        if u == v or len(labels) > n:
            break
    return sorted(set(labels)) if u == v else []


def _closed_bound(
    kind: ControlKind, unknown: Literal["inlet", "outlet"], h_known: float, hset: float
) -> tuple[Literal["upper", "lower"], float] | None:
    """The head X the closed-off side of a closed PRV or PSV may take at zero flow without
    the CLOSED rule opening it (``prv_status`` / ``psv_status``), given the other side's head;
    None if no X opens it. From the rules, with the closed-off side's head X:

    PRV, X at the inlet:  opens once X > H2 + Htol if H2 < Hset − Htol (ACTIVE above Hset +
                          Htol, OPEN below Hset − Htol), never otherwise -> X <= H2 + Htol
    PRV, X at the outlet: opens once X < Hset − Htol if H1 >= Hset + Htol (ACTIVE), once
                          X < H1 − Htol if H1 < Hset − Htol (OPEN), never otherwise
    PSV, X at the inlet:  opens once X > H2 + Htol if H2 > Hset + Htol (OPEN), once X exceeds
                          both Hset and H2 by Htol otherwise (ACTIVE)
    PSV, X at the outlet: opens once X < H1 − Htol if H1 >= Hset + Htol (ACTIVE), never
                          otherwise
    """
    if kind == "prv":
        if unknown == "inlet":
            return ("upper", h_known + HTOL) if h_known < hset - HTOL else None
        if h_known >= hset + HTOL:
            return "lower", hset - HTOL
        return ("lower", h_known - HTOL) if h_known < hset - HTOL else None
    if unknown == "inlet":
        return "upper", (h_known if h_known > hset + HTOL else max(hset, h_known)) + HTOL
    return ("lower", h_known - HTOL) if h_known >= hset + HTOL else None


def zero_flow_openings(
    built: BuiltNetwork,
    result: GgaResult,
    closed: dict[str, Control],
    states: list[LinkState],
    branches: "dict[str, BranchTracker] | None" = None,
) -> list[str]:
    """Closed elements bordering a closed-off section that the status rules would open at
    every head that section can take: they are re-opened (their ids returned).

    A section cut off by closed elements (e.g. the pipe between a pump and a check valve that
    closed in the same pass) gets no head from the GGA, and every rule tested against its
    NaN head keeps the element closed, so the elements would never be re-tested. At zero flow
    the section's head X is free, but each closed element bordering it stays closed only for
    some X (``*_status``, CLOSED branches):

        pump (gain = H_dis − H_suc):      H_suc − H_dis <= −s²H₀(0) (the gain stays above the
                                           shutoff head; a dead-headed pump puts s²H₀(0) on
                                           its closed-off side)
        check valve (head drop H1 − H2):  H1 − H2 <= h_c + Htol
        relief valve:                     H1 − H2 <= h_set + Htol (h_set: its cracking head)
        FCV:                              H1 − H2 <= Htol
        PRV / PSV:                        a bound on the closed-off side (``_closed_bound``)

    These are difference constraints in the section heads (a known head is a constant). The
    elements may all stay closed if the constraints have a solution, i.e. if their graph has
    no negative cycle (Bellman–Ford, ``_negative_cycle``). A negative cycle is a path through
    closed elements along which the heads the elements allow do not close up (the dead-headed
    pump's 34 m against the check valve's 12.5 m outlet): flow must start along it, so its
    elements are re-opened and the next solve decides. EPANET 2.2 never meets this: it keeps a
    1/CBIG conductance across closed links (hydcoeffs.c:531-536), so its cut-off nodes keep
    heads that its rules see. Elements whose two ports are both in one section, and PRVs or
    PSVs with no known side, give no constraint (they stay as they are).

    A floating section (``GgaResult.floating_sections``) is one more section with a free level
    X: it carries flow, and its heads are X plus its solved relative heads, so the elements
    bordering it are tested the same way. Neither kind holds assigned flows that do not balance
    (``closed_off_sections``); an element whose other side is a disconnected section gives no
    constraint here (``disconnected_openings`` tests it).

    A Crane branch leg held at zero flow (``_dead_band``, TSD §5.4 "Branches") is a closed link
    too, and the section beyond it is closed off by it as by a closed element: the leg holds
    only while its port's head lies in its zero-flow band (CLAUDE.md D9: closed elements around
    a closed-off section are re-tested), which bounds the section's level from both sides
    (``_border_constraints``). The held leg is no control: only the closed controls on a
    negative cycle are re-opened, and the leg is re-tested by its own rule
    (``release_held_legs``) once its port has a head again.
    """
    if not closed or not (result.isolated_nodes or result.floating_sections):
        return []
    section, shift = closed_off_sections(built, result, states)
    edges, ground = _border_constraints(built, result, closed, section, shift, branches)
    return [cid for cid in _negative_cycle(ground + 1, edges) if cid in closed]


def _border_constraints(
    built: BuiltNetwork,
    result: GgaResult,
    closed: dict[str, Control],
    section: dict[int, int],
    shift: dict[int, float],
    branches: "dict[str, BranchTracker] | None" = None,
) -> tuple[list[tuple[int, int, float, str]], int]:
    """The difference constraints of ``zero_flow_openings`` (its docstring): edges (u, v, w,
    element id) for x_v − x_u <= w over the section levels x_0 … x_{ground−1} and the ground
    variable x_ground = 0 that carries the known heads; returns (edges, ground).

    A lone held leg of ``branches`` (no partner) whose port lies in a free-level section adds
    two edges labelled with the branch id: low <= H_port <= high, its zero-flow band
    (``_dead_band``; TSD §5.4 "Branches": held while its head lies between the two patterns'
    zero-flow limits). The band is set by the heads of the branch's flowing ports, so it lies
    on their level: the known heads, or one floating section's (whose solved heads are the
    band's reference); a leg whose flowing ports lie on two levels, or on its port's own, gives
    no edge. A held pair (two legs facing each other across one pipe) gives none either: the
    pipe between them is its own section, bordered by nothing else."""
    net = built.network
    heads = result.heads
    ground = max(section.values()) + 1  # the variable of the known heads (value 0)
    cut_off = {v for nodes in result.disconnected_sections for v in nodes}
    q_scale = float(np.max(np.abs(result.flows), initial=0.0))
    no_flow = PATTERN_ZERO_RTOL * q_scale + CONTINUITY_ATOL  # ``branches.flow_pattern``'s

    def term(node: int) -> tuple[int, float]:
        """(variable, constant): H_node = x_variable + constant."""
        if node in section:
            return section[node], shift[node]
        return ground, float(heads[node])

    edges: list[tuple[int, int, float, str]] = []

    def difference(cid: str, a: int, b: int, c: float) -> None:
        """Constraint H_a − H_b <= c."""
        (xa, ca), (xb, cb) = term(a), term(b)
        if xa != xb:
            edges.append((xb, xa, c - ca + cb, cid))

    for cid, control in sorted(closed.items()):
        link = net.links[control.link]
        if link.start not in section and link.end not in section:
            continue
        if link.start in cut_off or link.end in cut_off:
            continue  # its other side has no level at all (``disconnected_openings``)
        if control.kind == "pump":
            pump = built.pumps[cid]
            difference(cid, link.start, link.end, -pump.curve.shutoff_head(pump.component.speed))
        elif control.kind in ONE_WAY:
            difference(cid, link.start, link.end, built.valves[cid].cracking_head + HTOL)
        elif control.kind == "fcv":
            difference(cid, link.start, link.end, HTOL)
        elif control.kind in ("prv", "psv"):
            if (link.start in section) == (link.end in section):
                continue
            unknown: Literal["inlet", "outlet"] = "inlet" if link.start in section else "outlet"
            node, other = (link.start, link.end) if unknown == "inlet" else (link.end, link.start)
            data = built.valves[cid]
            hset = setpoint_head(built, data, result.flows)
            bound = _closed_bound(control.kind, unknown, float(heads[other]), hset)
            if bound is None:
                continue
            x, c = term(node)
            side, value = bound
            if side == "upper":  # H_node <= value
                edges.append((ground, x, value - c, cid))
            else:  # H_node >= value
                edges.append((x, ground, c - value, cid))
    for bid, tracker in sorted((branches or {}).items()):
        if tracker.dead_leg is None or tracker.partner is not None:
            continue
        port = net.node_index[f"{bid}:{tracker.dead_leg}"]
        if port not in section:
            continue
        levels = {
            term(net.node_index[f"{bid}:{p}"])[0]
            for p in tracker.geometry.legs
            if p != tracker.dead_leg
        }
        if len(levels) != 1:
            continue
        [y] = levels
        x, c = term(port)
        if x == y:
            continue
        others = [p for p in tracker.geometry.legs if p != tracker.dead_leg]
        band = _dead_band(built, tracker, result.flows, heads)
        if band is not None:
            low, high = band.limits
        elif all(abs(float(result.flows[tracker.geometry.legs[p]])) <= no_flow for p in others):
            # No flow through the branch, to the flow its pattern counts as none (Newton can leave
            # some 1e-15 m³/s in it): no leg loses anything, so every port, the held one too, is
            # at one EGL (method 1.6.9).
            at = [term(net.node_index[f"{bid}:{p}"])[1] for p in others]
            low, high = min(at), max(at)
        else:
            continue
        edges.append((y, x, high - c, bid))  # H_port <= high, on the flowing ports' level y
        edges.append((x, y, c - low, bid))  # H_port >= low
    return edges, ground


LEVEL_SEARCH_LIMIT = 4096
"""Most combinations of state regions ``_level_changes`` tests in one outer iteration (each a
Bellman–Ford test); past it the statuses are left as they are for that pass."""


def _feasible_levels(
    n: int, edges: list[tuple[int, int, float, str]], ground: int, *, lowest: bool = False
) -> list[float] | None:
    """Values x with x_v − x_u <= w on every edge and x_ground = 0, or None if the constraints
    have no solution. Bellman–Ford from a virtual source joined to every variable gives the
    largest solution with every x <= 0; ``lowest`` solves for y = −x instead (each edge
    reversed), the smallest with every x >= 0. Both are then shifted to x_ground = 0."""
    if lowest:
        edges = [(v, u, w, label) for u, v, w, label in edges]
    dist = [0.0] * n
    for _ in range(n + 1):
        changed = False
        for u, v, w, _label in edges:
            if dist[u] + w < dist[v] - ZERO_FLOW_TOL:
                dist[v] = dist[u] + w
                changed = True
        if not changed:
            sign = -1.0 if lowest else 1.0
            return [sign * (d - dist[ground]) for d in dist]
    return None


@dataclass
class _Levelled:
    """A PRV or PSV with both ports in free-level sections (``_level_changes``)."""

    control: Control
    variables: tuple[int, int]
    """The section variable of its inlet and outlet node."""
    shifts: tuple[float, float]
    hset: float
    hml: float
    q: float


def _holding_regions(row: _Levelled) -> list[list[tuple[int, int, float, str]]]:
    """The levels at which the row's rule (``prv_status`` / ``psv_status``) keeps its OPEN or
    CLOSED status, as a union of regions, each a list of difference constraints on the section
    variables (``ground`` is not used: the setpoint bounds are against variable −1, replaced
    by the caller). A strict inequality of the rule is kept with Htol/2 to spare, so that a
    point on a region's edge keeps the status under the rule itself:

        PRV OPEN:    H2 <= Hset + Htol/2
        PRV CLOSED:  Hset − Htol <= H1 <= Hset + Htol/2;  or H1 >= Hset + Htol, H2 >= Hset − Htol;
                     or H1 <= Hset − 1.5 Htol, H1 − H2 <= Htol
        PSV OPEN:    H1 >= Hset − Htol
        PSV CLOSED:  H1 − H2 <= Htol;  or H1 <= Hset + Htol/2, H2 <= Hset + Htol
    """
    (x1, x2), (s1, s2), hset = row.variables, row.shifts, row.hset
    cid = row.control.component_id
    half = 0.5 * HTOL

    def upper(x: int, s: float, c: float) -> tuple[int, int, float, str]:  # x + s <= c
        return (-1, x, c - s, cid)

    def lower(x: int, s: float, c: float) -> tuple[int, int, float, str]:  # x + s >= c
        return (x, -1, s - c, cid)

    def difference(c: float) -> list[tuple[int, int, float, str]] | None:  # H1 − H2 <= c
        if x1 == x2:
            return [] if s1 - s2 <= c else None
        return [(x2, x1, c - s1 + s2, cid)]

    regions: list[list[tuple[int, int, float, str]] | None]
    status = row.control.status
    if row.control.kind == "prv":
        if status is Status.OPEN:
            regions = [[upper(x2, s2, hset + half)]]
        else:
            below = difference(HTOL)
            regions = [
                [lower(x1, s1, hset - HTOL), upper(x1, s1, hset + half)],
                [lower(x1, s1, hset + HTOL), lower(x2, s2, hset - HTOL)],
                None if below is None else [upper(x1, s1, hset - 3.0 * half), *below],
            ]
    elif status is Status.OPEN:
        regions = [[lower(x1, s1, hset - HTOL)]]
    else:
        regions = [difference(HTOL), [upper(x1, s1, hset + half), upper(x2, s2, hset + HTOL)]]
    return [r for r in regions if r is not None]


def _level_changes(
    built: BuiltNetwork,
    result: GgaResult,
    closed: dict[str, Control],
    members: list[Control],
    section: dict[int, int],
    shift: dict[int, float],
    avoid: Callable[[dict[str, Status]], bool] | None = None,
    branches: "dict[str, BranchTracker] | None" = None,
) -> dict[str, Status]:
    """New statuses for the PRVs and PSVs with both ports in free-level sections (inside one,
    or closed between two; ``_update_controls``). Their rules compare heads H = X + shift with
    their setpoint heads, so they depend on the sections' levels X, which are free but bounded
    by the closed elements around the sections (``closed``: the constraints of
    ``zero_flow_openings``) and by the zero-flow bands of the held legs of ``branches`` whose
    ports lie in them (``_border_constraints``). A held leg is no element to let go: its band is
    always kept, and its own rule re-tests it (``release_held_legs``).

    {} if one set of levels keeps every member's status and those elements closed. Otherwise
    the fewest elements are let go, members first, then the closed elements (in component
    order): at levels that hold all the others, the elements let go take the statuses their
    rules give there. Each member's status holds on a union of regions of difference
    constraints (``_holding_regions``), so a set of elements is held if one choice of region
    per member, with the remaining closed elements' constraints, has a solution
    (``_feasible_levels``); the rules of the elements let go are applied at that solution's
    highest levels, its lowest and their midpoint, and the first outcome that ``avoid`` does
    not reject (a state already solved) is taken, else the first outcome found. A PRV or PSV
    whose rule makes it active there, with the side it draws from (PRV inlet) or delivers to
    (PSV outlet) in a free-level section, cannot be active (no fixed head can supply or take its
    flow): it closes if it was open and opens if it was closed. At most LEVEL_SEARCH_LIMIT
    choices are tested."""
    edges, ground = _border_constraints(built, result, closed, section, shift, branches)
    n = ground + 1
    if _negative_cycle(n, edges):
        return {}  # zero_flow_openings re-opens closed elements first
    net = built.network
    heads, flows = result.heads, result.flows

    def term(key: str) -> tuple[int, float]:
        v = net.node_index[key]
        return (section[v], shift[v]) if v in section else (ground, float(heads[v]))

    rows: list[_Levelled] = []
    for control in members:
        data = built.valves[control.component_id]
        (x1, s1), (x2, s2) = term(data.inlet), term(data.outlet)
        q = float(flows[control.link])
        rows.append(
            _Levelled(
                control,
                (x1, x2),
                (s1, s2),
                setpoint_head(built, data, flows),
                open_loss(data, q),
                q,
            )
        )
    regions = [
        [[(ground if u < 0 else u, ground if v < 0 else v, w, c) for u, v, w, c in r] for r in rs]
        for rs in map(_holding_regions, rows)
    ]
    candidates = [row.control for row in rows] + [
        closed[cid] for cid in sorted({label for *_, label in edges}) if cid in closed
    ]

    def new_status(control: Control, levels: list[float]) -> Status:
        """The control's rule at heads H = X + shift for the given levels."""

        def head(key: str) -> float:
            x, c = term(key)
            return levels[x] + c

        q = float(flows[control.link])
        if control.kind == "pump":
            pump = built.pumps[control.component_id]
            gain = head(pump.discharge) - head(pump.suction)
            return pump_status(
                control.status, gain, q, pump.curve.shutoff_head(pump.component.speed)
            )
        data = built.valves[control.component_id]
        h1, h2 = head(data.inlet), head(data.outlet)
        if control.kind in ONE_WAY:
            return check_valve_status(control.status, h1 - h2, q, data.cracking_head)
        if control.kind == "fcv":
            valve = data.component
            assert isinstance(valve, ControlValve)
            return fcv_status(
                control.status, h1, h2, q, valve.setpoint, open_loss(data, valve.setpoint)
            )
        rule = prv_status if control.kind == "prv" else psv_status
        status = rule(
            control.status, h1, h2, setpoint_head(built, data, flows), open_loss(data, q), q
        )
        supply = data.inlet if control.kind == "prv" else data.outlet
        if status is Status.ACTIVE and term(supply)[0] != ground:
            # Active, it would pass flow to or from a side that no fixed head reaches (the
            # inner solve closes it, gga.py): it takes the other of open and closed instead,
            # as EPANET 2.2's badvalve tries open, then closed (``_open_bad_valves``).
            return Status.CLOSED if control.status is Status.OPEN else Status.OPEN
        return status

    first: dict[str, Status] | None = None
    budget = LEVEL_SEARCH_LIMIT
    for count in range(len(candidates) + 1):
        for let_go in itertools.combinations(range(len(candidates)), count):
            gone = {candidates[i].component_id for i in let_go}
            kept = [e for e in edges if e[3] not in gone]
            held = [regions[i] for i in range(len(rows)) if i not in let_go]
            for choice in itertools.product(*held):
                budget -= 1
                if budget < 0:
                    return first or {}
                extra = kept + [e for r in choice for e in r]
                high = _feasible_levels(n, extra, ground)
                if high is None:
                    continue
                if not let_go:
                    return {}
                low = _feasible_levels(n, extra, ground, lowest=True)
                assert low is not None
                middle = [(a + b) / 2.0 for a, b in zip(high, low, strict=True)]
                for levels in (high, low, middle):
                    changes = {
                        candidates[i].component_id: status
                        for i in let_go
                        if (status := new_status(candidates[i], levels)) is not candidates[i].status
                    }
                    if not changes:
                        continue
                    if avoid is None or not avoid(changes):
                        return changes
                    first = first or changes
    return first or {}


# --------------------------------------------------------------------------- branches


@dataclass(frozen=True)
class HeldStep:
    """A Crane branch's K held at the mean of the fluids values at two flow splits on either
    side of a step of the correlation (``_update_branch``): the record the results and the
    trace report, so the held K can be recomputed from fluids."""

    step: float
    """q at which the fluids function switches formula, between the two splits."""
    port: str
    """A path (its non-combined port) whose fluids K jumps at ``step``."""
    k_below: float
    k_above: float
    """That path's fluids K just below and just above the step (one-sided limits)."""
    splits: tuple[float, float]
    """The two splits q the flow alternated between (the earlier one first)."""
    k_at_splits: tuple[dict[str, float], dict[str, float]]
    """Port -> fluids K of each path at each of the two splits."""

    @property
    def mean(self) -> dict[str, float]:
        a, b = self.k_at_splits
        return {p: 0.5 * (a[p] + b[p]) for p in a}

    def holds(self, q: float | None) -> bool:
        """Whether a solved split still lies between the two splits, across the step."""
        low, high = sorted(self.splits)
        return q is not None and low <= q <= high


@dataclass
class BranchTracker:
    """The K values a crane-model branch uses in the inner solves, and their history."""

    geometry: BranchGeometry
    solution: BranchSolution
    history: list[BranchSolution] = field(default_factory=list)
    held_step: HeldStep | None = None
    """K held at the mean of the values at two splits on either side of a correlation step,
    while the solved split stays between them."""
    final: BranchSolution | None = None
    """The correlation at the final solved split (set when the branch stops changing): its K
    values agree with those the solve used to within K_TOL, and its path losses to within
    OFFSET_TOL."""
    final_flows: tuple[dict[str, float], float] | None = None
    """The port inflows and the network's largest flow ``final`` is the branch solution of,
    when it has not been built yet (``reported`` builds it, the first time it is needed)."""
    dead_leg: str | None = None
    """A leg held at zero flow because its port head lies between the zero-flow heads of the
    pattern with flow out through it and the pattern with flow in (see ``_dead_band``)."""
    dead_closures: int = 0
    partner: tuple[str, str] | None = None
    """(branch id, port id) of the leg held with ``dead_leg`` when the pipe on the held port
    leads straight to another crane-model branch: the two legs are held, and released,
    together (``release_held_legs``)."""

    def reported_solution(self, built: BuiltNetwork) -> BranchSolution:
        """``final`` (built from ``final_flows`` if need be), else the solution in use."""
        if self.final is None and self.final_flows is not None:
            inflow, q_scale = self.final_flows
            nu, g = built.fluid.kinematic_viscosity, built.g
            self.final = branch_solution(self.geometry, inflow, nu, g, q_scale)
            self.final_flows = None
        return self.final if self.final is not None else self.solution

    @property
    def averaged(self) -> bool:
        """K held at the mean across a correlation step (``held_step``)."""
        return self.held_step is not None


def _set_laws(built: BuiltNetwork, tracker: BranchTracker, solution: BranchSolution) -> None:
    """Set the branch's leg laws in the network to ``solution``'s, the tracker left as it is
    (``_apply`` records the change; ``_closed_state_holds`` puts the laws back after its trial)."""
    for port, leg in tracker.geometry.legs.items():
        law = built.network.links[leg].law
        assert isinstance(law, HeadOffsetLaw)
        leg_law = solution.combined_leg if port == solution.combined else solution.legs.get(port)
        if leg_law is None:
            law.set(0.0)
        else:
            law.set(0.0, leg_law.coefficient, leg_law.reference, leg_law.tangent)


def _apply(built: BuiltNetwork, tracker: BranchTracker, solution: BranchSolution) -> None:
    _set_laws(built, tracker, solution)
    tracker.solution = solution
    tracker.final = None
    tracker.final_flows = None
    tracker.history.append(solution)


def _k_change(a: BranchSolution, b: BranchSolution) -> float:
    return max((abs(a.k[p] - b.k[p]) for p in a.k), default=0.0)


DEAD_LEG_PROBE = 1.0e-6
"""Flow through a held (dead) leg, as a fraction of the through flow, at which the two
candidate patterns are evaluated for its zero-flow port heads (the q -> 0 limit)."""
MAX_DEAD_CLOSURES = 2
"""Times a branch leg may be held at zero flow during one solve (a guard against cycling)."""
MAX_BRANCH_RESTARTS = 2
"""Times the branch losses may be restarted from zero after a failed inner solve."""


def _roles(solution: BranchSolution) -> dict[str, int]:
    """+1 for a port with inflow, −1 with outflow, in a solution's pattern."""
    if solution.combined is None:
        return {}
    combined = 1 if solution.kind == "diverging" else -1
    return {solution.combined: combined, **dict.fromkeys(solution.k, -combined)}


def _flipping_leg(tracker: BranchTracker) -> str | None:
    """The one port whose flow direction differs between the last two patterns applied."""
    if len(tracker.history) < 2:
        return None
    a, b = _roles(tracker.history[-1]), _roles(tracker.history[-2])
    flipped = [p for p in a if p in b and a[p] != b[p]]
    return flipped[0] if len(flipped) == 1 and set(a) == set(b) else None


def _reversing_leg(tracker: BranchTracker) -> str | None:
    """A leg whose flow has just reversed back: the branch's last three patterns alternate
    (A, B, A) and differ in that one leg's flow direction. Such a leg cycles on its own,
    whatever the rest of the network does, so it is held at zero flow (``_dead_band``) at once
    rather than when the whole status vector repeats: in a long network legs join the
    alternation a few at a time, and the vector would not repeat until they all had."""
    h = tracker.history
    if len(h) < 3 or h[-1].pattern != h[-3].pattern or h[-1].pattern == h[-2].pattern:
        return None
    return _flipping_leg(tracker)


def _hold_dead_legs(
    built: BuiltNetwork, branches: dict[str, "BranchTracker"], dead: dict[str, str]
) -> None:
    """Hold each leg in ``dead`` (branch id -> port) at zero flow (``_dead_band``). If its pipe
    leads straight to another crane-model branch, that branch's leg carries the same flow and
    has a band of its own: the two are held as a pair, so that the pipe's head is tested
    against both bands (a lone held leg would see the other branch's zero-flow head at one edge
    of its band, and cycle)."""
    for bid, leg in sorted(dead.items()):
        if branches[bid].dead_leg is not None:
            continue  # already held, as the partner of an earlier leg
        branches[bid].dead_leg = leg
        branches[bid].dead_closures += 1
        partner = pipe_partner(built, branches, bid, leg)
        if partner is not None and branches[partner[0]].dead_leg is None:
            other = branches[partner[0]]
            other.dead_leg = partner[1]
            other.dead_closures += 1
            other.partner = (bid, leg)
            branches[bid].partner = partner


@dataclass(frozen=True)
class ZeroFlowBand:
    """A held leg's port heads in the limit of zero flow out through it (``h_out``) and in
    through it (``h_in``), and the port inflows of the two probes they were evaluated at."""

    h_out: float
    h_in: float
    probes: tuple[dict[str, float], dict[str, float]]
    """Port inflows (positive into the component) with flow just out through the leg, then
    just in."""
    q_scale: float

    def solution(self, built: BuiltNetwork, geometry: BranchGeometry, i: int) -> BranchSolution:
        """The branch solution of probe ``i`` (0: flow out through the leg, 1: in), the pattern
        a release re-opens the leg with. Built only when a leg is released: the band itself
        needs only the probes' path K values (``branches.path_k``, the same fluids calls)."""
        return branch_solution(
            geometry, self.probes[i], built.fluid.kinematic_viscosity, built.g, self.q_scale
        )

    @property
    def limits(self) -> tuple[float, float]:
        """(low, high). Normally h_out <= h_in; where the run pipes differ in size (outside the
        correlation's range) the two limits can swap, and the band is the interval between
        them either way."""
        return min(self.h_out, self.h_in), max(self.h_out, self.h_in)


def _dead_band(
    built: BuiltNetwork,
    tracker: BranchTracker,
    flows: FloatArray,
    heads: FloatArray,
    q_scale: float | None = None,
) -> ZeroFlowBand | None:
    """Port heads of a held leg in the limit of zero flow out through it and in through it,
    from the patterns on either side (they differ at zero flow, e.g. K = 1.0 diverging and
    −0.9 converging for an equal tee's branch); None if there is no through flow or a
    direction has no cited correlation (a wye's lateral carrying the combined flow). A Crane
    limit is the combined port's EGL ∓ K v_c²/(2g) (diverging: a loss from the combined port;
    converging: a loss towards it); a Darby limit (a tee run leg with the combined flow in the
    branch) is the branch port's EGL, the run leg's loss being on its own velocity, which
    vanishes with its flow."""
    geometry, dead = tracker.geometry, tracker.dead_leg
    assert dead is not None
    net = built.network
    leg_flows = {p: float(flows[k]) for p, k in geometry.legs.items()}
    others = [p for p in geometry.legs if p != dead]
    through = max(abs(leg_flows[p]) for p in others)
    q_in = next((p for p in others if leg_flows[p] < 0.0), None)
    q_out = next((p for p in others if leg_flows[p] > 0.0), None)
    if through == 0.0 or q_in is None or q_out is None:
        return None
    delta = DEAD_LEG_PROBE * through
    if q_scale is None:  # the network's largest flow
        q_scale = float(np.max(np.abs(flows), initial=0.0))
    limits: list[float] = []
    probes: list[dict[str, float]] = []
    for sign, other in ((1.0, q_in), (-1.0, q_out)):  # out through the dead leg, then in
        probe = dict(leg_flows)
        probe[dead] = sign * delta
        probe[other] -= sign * delta
        inflow = {p: -q for p, q in probe.items()}
        paths = path_k(geometry, inflow, q_scale)
        if paths.model not in ("crane", "darby") or paths.combined is None or dead not in paths.k:
            return None
        c = paths.combined
        h_c = float(heads[net.node_index[f"{geometry.component_id}:{c}"]])
        probes.append(inflow)
        k_dead = paths.k[dead]
        if k_dead is None:
            # A Darby run leg's loss is on its own velocity, which vanishes with its flow.
            limits.append(h_c)
            continue
        v_c = through / geometry.area[c]
        loss = k_dead * v_c * v_c / (2.0 * built.g)
        limits.append(h_c - loss if paths.kind == "diverging" else h_c + loss)
    return ZeroFlowBand(limits[0], limits[1], (probes[0], probes[1]), q_scale)


def _solution_from_flows(
    built: BuiltNetwork, tracker: BranchTracker, flows: FloatArray
) -> BranchSolution:
    """Pattern and K values at the solved split (design §5.4)."""
    geometry = tracker.geometry
    inflow = {port: -float(flows[leg]) for port, leg in geometry.legs.items()}
    q_scale = float(np.max(np.abs(flows), initial=0.0))
    return branch_solution(geometry, inflow, built.fluid.kinematic_viscosity, built.g, q_scale)


def _release(
    built: BuiltNetwork,
    tracker: BranchTracker,
    reopen: BranchSolution | None,
    flows: FloatArray,
) -> None:
    """Stop holding a leg and continue with the pattern ``reopen`` (None: the pattern of the
    solved flows, the held leg at zero flow)."""
    tracker.dead_leg = None
    tracker.partner = None
    tracker.held_step = None
    _apply(
        built,
        tracker,
        reopen if reopen is not None else _solution_from_flows(built, tracker, flows),
    )


def pipe_partner(
    built: BuiltNetwork, branches: "dict[str, BranchTracker]", branch_id: str, port: str
) -> tuple[str, str] | None:
    """The crane-model branch leg at the far end of the pipe on ``branch_id:port``, if any."""
    conn_id, end = built.port_connection[f"{branch_id}:{port}"]
    conn = built.connections[conn_id].connection
    other_id, other_port = (
        (conn.to_component_id, conn.to_port_id)
        if end == "from"
        else (conn.from_component_id, conn.from_port_id)
    )
    if other_id == branch_id or other_id not in branches:
        return None
    return other_id, other_port


def held_pair_head(
    built: BuiltNetwork,
    a: BranchTracker,
    b: BranchTracker,
    flows: FloatArray,
    heads: FloatArray,
) -> float | None:
    """The head reported in the pipe between two held legs: the middle of the overlap of the
    two zero-flow bands (any head in it satisfies both tees at zero flow); None if a band is
    unavailable."""
    q_scale = float(np.max(np.abs(flows), initial=0.0))
    band_a = _dead_band(built, a, flows, heads, q_scale)
    band_b = _dead_band(built, b, flows, heads, q_scale)
    if band_a is None or band_b is None:
        return None
    (low_a, high_a), (low_b, high_b) = band_a.limits, band_b.limits
    return 0.5 * (max(low_a, low_b) + min(high_a, high_b))


@dataclass
class _Release:
    """How far a held leg (or pair) is from a zero-flow solution, and how to release it."""

    violation: float
    """m by which the port head lies outside the band (or the two bands miss each other);
    inf when a band cannot be evaluated."""
    trackers: list[BranchTracker]
    reopen: list[tuple[ZeroFlowBand, int] | None]
    """Per tracker, the band and probe (0: flow out through the leg, 1: in) whose pattern it
    re-opens with (``ZeroFlowBand.solution``); None: the pattern of the solved flows."""


def _held_release(
    built: BuiltNetwork,
    tracker: BranchTracker,
    flows: FloatArray,
    heads: FloatArray,
    branches: dict[str, BranchTracker],
    q_scale: float | None = None,
    runaway: Mapping[int, float] | None = None,
) -> _Release | None:
    """The release a held leg needs, or None while holding it is a zero-flow solution.

    A lone held leg: its port head, set by the network beyond it, must lie in its zero-flow
    band (``_dead_band``); below the band the outside pulls flow out through the leg, above
    it pushes flow in. A held pair (two legs facing each other across one pipe): with zero
    flow the pipe's two ends share one head, which must lie in both bands, so the pair holds
    while the bands overlap; once band A lies wholly above band B, flow starts from A to B (A's
    head with flow just leaving it exceeds B's head with flow just entering it), and from B to
    A in the mirror case. A leg whose band cannot be evaluated (no through flow, or a direction
    without a cited correlation) is released: holding it could not be shown to be a solution.

    ``runaway``: the level of each node of a disconnected section (``_runaway_levels``). A
    lone held leg whose port lies in one has no solved head there, but no head in its band
    either: the section's level runs away (TSD §5.4 "Disconnected sections"), below the band
    with a net demand, so flow is pulled out through the leg, above it with a net supply, so
    flow is pushed in, as ``disconnected_openings`` re-opens the closed elements around such a
    section (CLAUDE.md D9). A port in a closed-off section has no head (NaN) and keeps its
    hold here: the closed elements around that section are re-tested against the band
    instead (``zero_flow_openings``).
    """
    band = _dead_band(built, tracker, flows, heads, q_scale)
    if tracker.partner is not None:
        partner = branches[tracker.partner[0]]
        band_b = _dead_band(built, partner, flows, heads, q_scale)
        pair = [tracker, partner]
        if band is None or band_b is None:
            return _Release(math.inf, pair, [None, None])
        (low_a, high_a), (low_b, high_b) = band.limits, band_b.limits
        if low_a - high_b > HTOL:
            return _Release(low_a - high_b, pair, [(band, 0), (band_b, 1)])  # out of A, into B
        if low_b - high_a > HTOL:
            return _Release(low_b - high_a, pair, [(band, 1), (band_b, 0)])
        return None
    dead = tracker.dead_leg
    assert dead is not None
    port = built.network.node_index[f"{tracker.geometry.component_id}:{dead}"]
    h_port = (runaway or {}).get(port, float(heads[port]))
    if math.isnan(h_port):
        return None  # closed off beyond the leg: no flow whatever the band
    if band is None:
        return _Release(math.inf, [tracker], [None])
    low, high = band.limits
    if low - h_port > HTOL:
        return _Release(low - h_port, [tracker], [(band, 0)])  # the outside pulls flow out
    if h_port - high > HTOL:
        return _Release(h_port - high, [tracker], [(band, 1)])  # the outside pushes flow in
    return None


def release_held_legs(
    built: BuiltNetwork,
    branches: dict[str, BranchTracker],
    flows: FloatArray,
    heads: FloatArray,
    disconnected: Sequence[Sequence[int]] = (),
) -> list[str]:
    """Release the held leg (or pair) furthest from a zero-flow solution, and every one whose
    band cannot be evaluated or whose port lies in a disconnected section (``disconnected``:
    ``GgaResult.disconnected_sections``, whose levels run away, ``_held_release``); the ids of
    the branches released. One at a time, like an active-set method: releasing a leg moves the
    heads the other held legs see, and releasing them all at once can send their flows back and
    forth."""
    candidates: list[_Release] = []
    seen: set[str] = set()
    q_scale = float(np.max(np.abs(flows), initial=0.0))
    runaway = _runaway_levels(built, disconnected)
    for bid, tracker in sorted(branches.items()):
        if tracker.dead_leg is None or bid in seen:
            continue
        seen.add(bid)
        if tracker.partner is not None:
            seen.add(tracker.partner[0])
        release = _held_release(built, tracker, flows, heads, branches, q_scale, runaway)
        if release is not None:
            candidates.append(release)
    if not candidates:
        return []
    worst = max(candidates, key=lambda r: r.violation)
    chosen = [r for r in candidates if math.isinf(r.violation)] or [worst]
    released: list[str] = []
    for release in chosen:
        for tracker, reopen in zip(release.trackers, release.reopen, strict=True):
            pattern = (
                None if reopen is None else reopen[0].solution(built, tracker.geometry, reopen[1])
            )
            _release(built, tracker, pattern, flows)
            released.append(tracker.geometry.component_id)
    return released


def _update_branch(
    built: BuiltNetwork,
    tracker: BranchTracker,
    flows: FloatArray,
    steady_solves: int = 3,
    q_scale: float | None = None,
) -> bool:
    """New pattern and K from the solved split (design §5.4); True if the branch changed. A
    held leg stays at zero flow here (``release_held_legs`` decides when it re-opens).

    ``steady_solves``: how many of the latest inner solves, this one included, ran with the
    same pump and valve statuses. A split that returns to where it was two solves ago is K
    alternating across a step only if all three solves had the same statuses (otherwise the
    statuses moved it), and a K held across a step is released once the statuses change.
    ``q_scale``: the network's largest flow, max |flows| (computed if not given).

    A Crane branch whose pattern stays is decided first from the fluids K values and the split
    alone (``branches.path_k``, the same calls ``branch_solution`` makes): when it does not
    change, its leg laws are not built (``final`` is built from the same flows when it is
    reported). Every other case builds the solution and decides as below; the outcome is the
    same either way."""
    geometry = tracker.geometry
    inflow = {port: -float(flows[leg]) for port, leg in geometry.legs.items()}
    if q_scale is None:
        q_scale = float(np.max(np.abs(flows), initial=0.0))
    old = tracker.solution
    paths = path_k(geometry, inflow, q_scale)
    if (
        paths.model == "crane"
        and old.model == "crane"
        and paths.pattern == old.pattern
        and set(paths.k) == set(old.k)
        and paths.combined is not None
    ):
        if tracker.held_step is not None:
            if steady_solves >= 2 and tracker.held_step.holds(paths.split):
                tracker.final = tracker.solution
                tracker.final_flows = None
                return False  # held at the mean while the split stays across the step
        else:
            k_new = {p: k for p, k in paths.k.items() if k is not None}
            k_used: dict[str, float] = {}
            for port in k_new:
                law = built.network.links[geometry.legs[port]].law
                assert isinstance(law, HeadOffsetLaw)
                k_used[port] = (
                    law.k(flows) + old.k_common if law.tangent is not None else old.k[port]
                )
            dk_new = max((abs(k_new[p] - k_used[p]) for p in k_new), default=0.0)
            offset_new = 0.0
            v_c = float(flows[geometry.legs[paths.combined]]) / geometry.area[paths.combined]
            for port in k_new:  # every Crane leg is referenced to the combined leg
                offset_new = max(
                    offset_new, abs(k_new[port] - k_used[port]) * v_c * v_c / (2.0 * built.g)
                )
            if dk_new <= K_TOL and offset_new <= OFFSET_TOL:
                tracker.final = None
                tracker.final_flows = (inflow, q_scale)
                return False
    new = branch_solution(geometry, inflow, built.fluid.kinematic_viscosity, built.g, q_scale)
    if new.pattern != old.pattern or new.model != old.model or set(new.k) != set(old.k):
        tracker.held_step = None
        _apply(built, tracker, new)
        return True
    if tracker.held_step is not None:
        if steady_solves >= 2 and tracker.held_step.holds(new.split):
            tracker.final = tracker.solution
            tracker.final_flows = None
            return False  # held at the mean while the split stays across the step
        # Other elements' statuses changed, or the split has left the two splits the mean was
        # taken between: the correlation at the solved split applies again (a split that still
        # alternates across the step is held again once the statuses settle).
        tracker.held_step = None
        _apply(built, tracker, new)
        return True
    # The K each leg's law used at these flows (its tangent in q, or the frozen Darby K).
    used: dict[str, float] = {}
    for port in new.k:
        law = built.network.links[geometry.legs[port]].law
        assert isinstance(law, HeadOffsetLaw)
        used[port] = law.k(flows) + old.k_common if law.tangent is not None else old.k[port]
    dk = max((abs(new.k[p] - used[p]) for p in new.k), default=0.0)
    d_offset = 0.0
    for port, leg_law in new.legs.items():
        v = float(flows[leg_law.reference]) / new.reference_area[port]
        d_offset = max(d_offset, abs(new.k[port] - used[port]) * v * v / (2.0 * built.g))
    if dk <= K_TOL and d_offset <= OFFSET_TOL:
        tracker.final = new
        tracker.final_flows = None
        return False
    previous = tracker.history[-2] if len(tracker.history) >= 2 else None
    if (
        dk > K_TOL
        and previous is not None
        and previous.pattern == new.pattern
        and set(previous.k) == set(new.k)
        and _k_change(previous, new) <= K_TOL
    ):
        # K jumps back and forth (by more than K_TOL each step) between two values it keeps
        # returning to. A converging sequence whose steps are already below K_TOL is left to
        # converge.
        held = _held_step(geometry, old, new) if steady_solves >= 3 else None
        if held is not None:
            # The split alternates across a step of the correlation: hold the mean of the
            # fluids values at the two splits (flagged) while the split stays between them.
            tracker.held_step = held
            _apply(built, tracker, new.with_k(held.mean, built.g))
            return True
        # A smooth stretch of the correlation (no step between the splits), or a split moved
        # back and forth by status changes: under-relax the update (K halfway from the value
        # the leg law gave at the solved flows to the correlation's value at the solved split,
        # the slope kept) and carry on.
        _apply(built, tracker, new.damped({p: 0.5 * (new.k[p] + used[p]) for p in new.k}))
        return True
    _apply(built, tracker, new)
    return True


CRANE_STEPS = (0.4, 0.5, 0.6)
"""Flow fractions q at which the fluids 1.3.1 Crane tee functions switch formula (G, C, M;
research notes fluids_reference.md §1.8.5). Whether K actually jumps there depends on the
function, β and the angle (``crane_step``): at q = 0.5 K_run_diverging_Crane only changes slope,
and below 75° K_branch_diverging_Crane steps at 0.4 or at 0.6 only."""
STEP_PROBE = 1.0e-7
"""Offset in q at which the correlation is sampled either side of a candidate step; its
one-sided limits at the step are extrapolated linearly from two samples on each side."""


def crane_step(
    geometry: BranchGeometry, solution: BranchSolution, qa: float, qb: float
) -> tuple[float, str, float, float] | None:
    """A step of the pattern's fluids K(q) between the splits qa and qb: (q, port, K just
    below, K just above) for the first path whose K jumps by more than K_TOL at one of
    CRANE_STEPS between them, or None where every path's K is continuous there."""
    low, high = min(qa, qb), max(qa, qb)
    for step in CRANE_STEPS:
        if not low <= step <= high:
            continue
        b2, b1 = (crane_k(geometry, solution, step - d) for d in (2 * STEP_PROBE, STEP_PROBE))
        a1, a2 = (crane_k(geometry, solution, step + d) for d in (STEP_PROBE, 2 * STEP_PROBE))
        for port in b1:
            below, above = 2.0 * b1[port] - b2[port], 2.0 * a1[port] - a2[port]
            if abs(above - below) > K_TOL:
                return step, port, below, above
    return None


def _held_step(
    geometry: BranchGeometry, old: BranchSolution, new: BranchSolution
) -> HeldStep | None:
    """The step to hold K across when the split alternates between ``old``'s and ``new``'s
    (None: no Crane split, or no step of the correlation between them)."""
    qa, qb = old.split, new.split
    if qa is None or qb is None or new.model != "crane":
        return None  # no Crane split (Darby legs: smooth in Re)
    found = crane_step(geometry, new, qa, qb)
    if found is None:
        return None
    step, port, k_below, k_above = found
    return HeldStep(
        step,
        port,
        k_below,
        k_above,
        (qa, qb),
        (crane_k(geometry, new, qa), crane_k(geometry, new, qb)),
    )


def initial_solution() -> BranchSolution:
    """Zero losses: an ideal junction, the no-flow solution of every pattern."""
    return BranchSolution("no flow", None, "none", "none", correlation="no flow")


def initial_branches(built: BuiltNetwork) -> dict[str, BranchTracker]:
    """Crane-model branches start as ideal junctions (zero offsets, the no-flow solution)."""
    trackers: dict[str, BranchTracker] = {}
    for cid, geometry in built.branches.items():
        comp = built.components[cid]
        if not isinstance(comp, TeeBranch | WyeBranch) or comp.loss_model != "crane":
            continue
        tracker = BranchTracker(geometry, initial_solution())
        _apply(built, tracker, tracker.solution)
        tracker.history.clear()
        trackers[cid] = tracker
    return trackers


# --------------------------------------------------------------------------- outer loop


@dataclass(frozen=True)
class HeldPump:
    """A fixed-speed pump held running above its shutoff head (``_no_fixed_point``), with its
    closed state at the final state of every other element (``_closed_state_holds``), which does
    not hold: the trace states both (CLAUDE.md D10)."""

    closed_head: float | None
    """EGL_d − EGL_s across it closed, at zero flow, m, as its own rule saw it; None where it
    saw none (a side of it closed off, re-tested by ``zero_flow_openings``) or that solve did
    not converge (``closed_converged``)."""
    closed_converged: bool
    changed: tuple[str, ...] = ()
    """The elements whose status rules change their statuses in that closed state: the pump
    itself where its rule re-opens it, or others."""
    unsettled: tuple[str, ...] = ()
    """The crane-model branches whose losses still changed after MAX_OUTER_ITERATIONS solves of
    that closed state: no closed state is shown to hold (``closed_head`` is None)."""


SEARCH_PARTS = 4
"""Equal parts of each piece of a pump's curve between two of its points where the curve rises,
whose flows the search for its first crossing scans (``_first_running_point``): 3 flows inside
each such piece besides the curve's points (proposal solver-limits.md §4)."""
SEARCH_HALVINGS = 12
"""Halvings of the first scanned flow toward zero flow where its balance is already ≤ 0
(``_first_running_point``; proposal solver-limits.md §4)."""
SEARCH_XTOL = 1.0e-8
"""brentq's absolute flow tolerance on a crossing, as a fraction of the curve's last flow at its
speed, s x_last (``_first_running_point``). The design's 'lean' tolerance (with 2 parts it gave the
same answers as 1e-12 on all 687 × 2 retried line runs of the 1.6.6 review's families, with both
OpenBLAS kernels; design A-first-root, option (b)'s variants; proposal solver-limits.md §4).
Measured with SEARCH_PARTS = 4 as built (T1 and T2), over the five families and the k166 sweep with
both kernels: every searched line answer (1,371) at its first root by brentq on the line's own
laws, a median of 11 solves per search that found a crossing (1,509 searches; the design's 4 parts
at 1e-12 took 15); against 1e-12 in the design's and the review's prototypes, three parallel
stations at the tie end in another of the states their rules keep (round-off decides it, A-3). The
crossing is only the open state's start: the solve from there converges to the project's own
tolerance."""
CLOSED_TIE_ULPS = 8
"""ulps of a closed pump's shutoff head s²H₀(0) within which the head across it is a tie decided by
round-off (``closed_tie_band``)."""
CLOSED_TIE_HEAD = 1.0e-9
"""m: the least band of the closed tie (``closed_tie_band``), about 1e-5 Pa of water."""


def closed_tie_band(shutoff: float) -> float:
    """m: the round-off band about a closed fixed-speed pump's shutoff head s²H₀(0) within which
    the head across it, EGL_d − EGL_s, is a tie: max(CLOSED_TIE_ULPS ulp of s²H₀(0),
    CLOSED_TIE_HEAD), so 1e-9 m wherever s²H₀(0) is below 2²⁰ m (about 1.05e6 m; proposal
    solver-limits.md §4, the closed tie's trigger, T3).

    Measured (the T3 measurement over the 1.6.6 review's five families, 3,284 networks, with
    OpenBLAS's Haswell and default kernels): the closed rising pumps at convergence sit, at the
    round-off ties, 1 to 8 ulp of the shutoff head from it (random lines, two at exactly 8),
    1 to 3 (parallel stations), and 2 to 4 (series) plus one at 28 ulp (9.95e-14 m, a series pump
    whose heads either side are near 62 m: the round-off of a gain scales with those heads, not
    with the shutoff head, hence the 1e-9 m floor). The smallest genuine offset in the families is
    1e-6 m (R2 at +1e-6 m, where CS-2's held-at-no-flow state is the owner's answer), then 1.3e-3 m
    (parallel) and 1e-2 m (series): three orders and more above the band, and with it the trigger
    never fired there. The 8-ulp band alone gave the same answers, but two ties sit on its edge and
    one beyond it. A user's genuine offset below 1e-9 m would also count as a tie; none exists in
    the families. HTOL (1e-4 m), the design review's band, fired on 86 networks per kernel at
    +1e-6 m.

    The band also holds the inputs' round-off, which no solve changes: levels typed 5.711 m and
    25.411 m differ by 19.700000000000003 m as doubles, 3.6e-15 m above a 19.7 m shutoff head (the
    review of slice A, CORRECTNESS-1: 43 of 600 random typed ties were so above it). A pump
    re-opened at the closed tie keeps the tie so decided: its rule re-opens it at a head within the
    band for the rest of the run (``_update_controls``' ``tied``), so that from its crossing it is
    held running, as at an exact tie (``_no_fixed_point``), where its rule would otherwise close it
    again at its crossing and its closed state hold at the same gain. So a genuine offset below
    1e-9 m runs too (the review's two-maxima line 1e-10 m above the tie at its first crossing)."""
    return max(CLOSED_TIE_ULPS * math.ulp(shutoff), CLOSED_TIE_HEAD)


def at_closed_tie(gain: float, shutoff: float) -> bool:
    """Whether a closed fixed-speed pump's head gain EGL_d − EGL_s, as its rule saw it
    (``pump_status``: CLOSED -> OPEN if gain <= s²H₀(0)), lies within the closed tie's band of its
    shutoff head (``closed_tie_band``), where round-off, of the inputs or of the linear solve's last
    bits, may decide whether its rule re-opens it. A gain that is not finite is never a tie: NaN
    where a side of the pump has no head (closed off), which ``zero_flow_openings`` re-tests, and an
    infinite one."""
    return math.isfinite(gain) and abs(gain - shutoff) <= closed_tie_band(shutoff)


@dataclass(frozen=True, eq=False)
class FirstRunningPoint:
    """The first crossing of a fixed-speed pump's own head balance at the scanned flows
    (``_first_running_point``): the flow at which its open state's solve starts (method 1.6.7)."""

    flow: float
    """Q, m³/s: the crossing Brent's method found within ``bracket``."""
    flows: FloatArray
    """Every link's flow, m³/s, of the network solved with the pump's flow fixed at ``flow``."""
    bracket: tuple[float, float]
    """(Q_low, Q_high), m³/s: neighbouring flows of the scan (or the halvings toward zero flow),
    the balance m(Q_low) > 0 ≥ m(Q_high), with m > 0 at every scanned flow below Q_low."""
    solves: int
    """Solves of the network at fixed flows the search ran."""


SearchMissReason = Literal["no_crossing", "halvings", "no_head"]


@dataclass(frozen=True, eq=False)
class SearchMiss:
    """A search for the first crossing at the scanned flows that found none
    (``_first_running_point``): the pump stays where the run takes it without the search, as on
    1.6.6, and the search's solves at fixed flows are counted (CLAUDE.md D10: the trace and the
    methods summary say so)."""

    reason: SearchMissReason
    """'no_crossing': m > 0 at every scanned flow (no crossing within the curve's points);
    'halvings': m ≤ 0 at the first scanned flow and at each of its SEARCH_HALVINGS halvings toward
    zero flow; 'no_head': a solve at a fixed flow had no head across the pump."""
    flow: float
    """Q, m³/s: the last fixed flow solved: the curve's last point ('no_crossing'), the last
    halving ('halvings'), or the flow whose solve had no head ('no_head')."""
    solves: int
    """Solves of the network at fixed flows the search ran."""
    iterations: int
    """Newton iterations of those solves."""


SearchTriggerKind = Literal["retry", "zero_flow", "closed_tie"]


class SearchTrigger(NamedTuple):
    """Why a fixed-speed pump was searched for its first crossing (``_outer_loop``; CLAUDE.md
    D10: its trace opens with it, the review of slice A, TRACEABILITY-3)."""

    kind: SearchTriggerKind
    """'retry' (the first trigger): its rule closed it on reverse flow alone in a cycle and
    re-opened it, the only pump retried in that step, none held (``_no_fixed_point``);
    'zero_flow' (the second): converged open at |Q| ≤ Qtol; 'closed_tie' (the third): converged
    closed with the head across it within ``closed_tie_band`` (``OuterLoopResult.closed_ties``)."""
    flow: float
    """Q through it, m³/s, in the solve that decided the search."""


@dataclass
class SearchAllowance:
    """The solves at fixed flows that the searches for a first crossing (``_first_running_point``)
    of one curve's point solves may run together (``search_allowance``; the review of slice A,
    ADVERSARIAL-2): every point of a system curve or a pump group's curve is a solve, in which a
    pump is searched as in a solve, and a search that finds nothing at one point is made again at
    the next. Once the searches have run ``solves``, the curve's later runs of the outer loop take
    no search, the loop of 1.6.6 (``run_outer_loop``). Counted in the order the points are solved,
    so the same request leaves out the same runs on every host."""

    solves: int
    """The solves at fixed flows the curve's searches may run, its number of points: one per
    point, so that the searches add at most about the curve's own solves, and one search more
    (a design choice, reversible under CLAUDE.md D14). As first built, with no allowance, the
    review's /system-curve of a pump beside a second tie line whose 50-point curve rises to its
    end, and a 40-rung Crane ladder, searched that line at every point, 196 solves at fixed flows
    each finding nothing, and lost 23 to 24 of its 41 points to the 45 s budget (8 s before)."""
    spent: int = 0
    """The solves at fixed flows the curve's searches have run."""
    left_out: int = 0
    """The runs of the outer loop that took no search because ``spent`` had reached ``solves``."""


_allowance: ContextVar[SearchAllowance | None] = ContextVar("search_allowance", default=None)


@contextmanager
def search_allowance(points: int) -> Iterator[SearchAllowance]:
    """The searches of the solves run inside, a curve's ``points`` points, share one allowance of
    solves at fixed flows (``SearchAllowance``); outside any, a solve searches without one. One
    entered inside another shares the outer allowance, so that a curve's searches are bounded once.
    A pump group's system curve enters two one after the other, never nested: its group curve's
    rises that set a default flowMax have one, and its grid and limit points another, which its
    case's solve, its duty's point and its duty's first start, solves its pump's own curve does
    not make, do not spend, so that its grid's starts where a pump's own /system-curve's does
    (``pump_groups.group_system_curve``; CLAUDE.md D21; the cross-slice review of the solver
    limits, CR-1: as built through b5aa17d the group curve's rises shared the curve's allowance,
    and the duty's point spent it too)."""
    outer = _allowance.get()
    if outer is not None:
        yield outer
        return
    allowance = SearchAllowance(points)
    token = _allowance.set(allowance)
    try:
        yield allowance
    finally:
        _allowance.reset(token)


def search_allowance_words(allowance: SearchAllowance, points: str) -> str:
    """CLAUDE.md D10: where a curve's ``search_allowance`` left the search out of runs of its
    points' solves, how many and why; ``points`` names the points ('its points')."""
    return (
        f"the search for a first crossing (method 1.6.7) was left out of {allowance.left_out} of "
        f"{points}' solves, the searches of the points before having run {allowance.spent} solves "
        f"at fixed flows, at least the curve's allowance of {allowance.solves}, one per point "
        "(status.search_allowance)"
    )


@dataclass(frozen=True, eq=False)
class DroppedRun:
    """A run of ``run_outer_loop``'s chain that ended without converging and that the next run
    replaced (proposal solver-limits.md §4, the chain): its iterations are counted in the answer's
    (CLAUDE.md D10: the trace and the methods summary say so)."""

    searches: dict[str, FirstRunningPoint]
    """The pumps whose open state the run started from the first crossing at the scanned flows."""
    missed: dict[str, SearchMiss]
    """The pumps whose search in the run found no crossing."""
    forwarded: tuple[str, ...]
    """The retried pumps the run solved once more from their curve's highest point's flow
    (``_forward_flow``; method 1.6.6)."""
    triggers: dict[str, SearchTrigger]
    """Why each pump of ``searches`` and ``missed`` was searched."""
    without: Literal["search", "forward step"]
    """What the next run left out: the search (1.6.6's loop) where a search in this run found a
    crossing, else the forward step (1.6.5's loop)."""
    outer_iterations: int
    """The run's own outer iterations."""
    inner_iterations: int
    """The run's own Newton iterations, its searches' solves at fixed flows included."""
    message: str
    """The run's own words for why it did not converge."""


class ClosedTrial(NamedTuple):
    """The closed-state check of a held pump (``_closed_state_holds``)."""

    holds: bool
    held: HeldPump
    """The record the trace reports."""
    solve: GgaResult
    """The trial's last solve."""
    settled: dict[str, BranchTracker]
    """Copies of the branch trackers, their losses settled for the closed state."""
    iterations: int
    """Newton iterations over every solve of the trial."""


BridgeRerun = Literal[
    "converged",
    "its_reason",
    "first_stands",
    "unresolved",
    "overflow",
    "out_of_time",
    "left_out",
]
"""Which answer stands after the runs again with bridge steps (``run_outer_loop``, step 4;
``_bridge_rerun``): 'converged', theirs, converged; 'its_reason', theirs, not converged, where the
first ended on a singular step and they end for a reason of the network's, not on an inner
solve that failed; 'first_stands', the first's, they too not converged; 'unresolved', the
first's, where theirs would stand but rests on a status rule decided within the round-off of
the EGLs at its element's ends (``gga.BridgeSteps.unresolved``); 'overflow', the first's, where
they converged with EGLs whose pressures are not finite numbers (``_pressures_finite``);
'out_of_time', the first's, the request's deadline reached during them; 'left_out', the
first's, not run again: the bound's runs again without a converged answer that stands had come
to outnumber those that converged by two, or one had run out of the request's time budget
(``RerunBound``)."""

RerunRole = Literal["answer", "outside", "finding", "aside"]
"""What a solve is to the bound on the run again with bridge steps (``run_outer_loop``'s
``rerun``; F4-F1, docs/proposals/solver-limits.md §10, decided on the design's measurement, and
the review of F4-F1):
- 'answer': its answer is an answer reported, or the state one is read from, or the next solve's
  start (a solve, a curve point's solve from a neighbour or the initial state inside the window
  and its retries, a pump group's group-curve case and rises, a goal seek's trial): it runs again
  where step 4 says, unless the bound has ended, and counts against the bound;
- 'outside': a system curve point's solve below the floor or beyond the flow limit, by more than
  the margin (``system_curve._below_floor``, ``_beyond_limit``), which no steady state carries
  (B-bounds' least cuts) and whose answer the refusal replaces unless it converges at a switch:
  it never runs again (of 10,643 such runs again in the bare runs of the merge of B-bounds' 167
  meeting networks, 5,322 with SkylakeX's OpenBLAS kernel and 5,321 with Haswell's, none
  converged, nor 29 in the corpus), and counts for nothing;
- 'finding': a solve read for a claim, for words or, where the move engine keeps a held-open FCV
  at its switch (``system_curve.KeptSwitch``), for the point's head, never as the next solve's
  start (a point's states with FCVs held open at a limit or floor, until one of them has run
  again without a converged answer that stands, ``system_curve._held_solve``; a group system
  curve's first start at its duty, ``system_curve.first_start``; a point's anchor probe's held
  levels, ``system_curve._anchored_closed_cut``, which pass ``bridges`` and so take no step 4 at
  all: the merge of B-closed and F4-F1): it runs again wherever step 4 says, the bound ended or
  not, and counts for nothing;
- 'aside': a solve the bound does not count but does stop: it runs again where step 4 says unless
  the bound has ended ('left_out'), and counts for nothing. A group system curve's case solve and
  its duty's point (``pump_groups.group_system_curve``), which its pump's own /system-curve does not
  solve: not counted, its grid starts from the bound the pump's own curve starts from, so that a
  station of one pump gives its pump's /system-curve bit for bit at every flow of its grid but the
  duty's own (CLAUDE.md D21; the review of F4-F1, F-1: counted, a converged run again of the case
  kept the group's grid running again where the pump's own curve had ended its bound, 9 of 11 points
  apart on F4's comb of 20 gates before a plug); the case's solve comes first in its request or
  call, and before the duty's point only the group curve's rises that set a default flowMax run
  (counted, so they can end the bound there; for a station of one pump none ran again in the
  measured sets, and with flowMax given none run). And a point's held-open states after one of them
  has run again without a converged answer that stands (``system_curve._held_solve``; F-2: 20 FCVs
  across a cut beside F4's failing comb, each such state running again and failing, took the whole
  45 s budget with Haswell's kernel, the limit point not computed)."""

RerunScope = Literal["request", "call"]
"""Whose bound it is (``rerun_bound``): an API request's (``workers.run_solve``), or, outside any
request, one call's of ``solve_project``, ``system_curve``, ``pump_groups.group_curve``,
``pump_groups.group_system_curve`` or ``goal_seek.goal_seek_case``."""


@dataclass
class RerunBound:
    """The runs again with bridge steps (``run_outer_loop``, step 4) of one API request's solves,
    or of one call's outside a request (``rerun_bound``; the slice's review, F4, decided at the
    merge of slices A and C, and F4-F1, as an engineering bound, like a curve's
    ``SearchAllowance``, a designers' choice reversible under CLAUDE.md D14). A request that
    solves many times (a system curve's points, a pump group's curves, a goal seek's trials,
    /solve's own system curves) runs again at every solve that ends not converged on a bridgeable
    singular step; where those runs again fail, each costs what it costs once: the review's comb
    of 100 nearly closed gates behind one, whose /system-curve took 0.38 s on 1.6.6, ran again at
    every one of its 41 points (about 2.8 s each with SkylakeX's OpenBLAS kernel) and ran out of
    the 45 s budget with 25 or 26 points not computed.

    Its 'answer' solves (``RerunRole``) count: once those whose run again ended without a
    converged answer that stands (any ``BridgeRerun`` but 'converged': its own reason, the first's
    message, round-off or overflow) outnumber those that converged by two (``failed >
    converged + 1``), or at once where one ran out of the request's time budget ('out_of_time',
    after which nothing can be computed anyway), the bound has ended: the later 'answer' solves
    take none and keep their first run's answer ('left_out'). 'outside' solves never run again,
    'finding' solves always may, and 'aside' solves may until the bound has ended; none of them
    counts. Counted in the order the solves run, so the same request leaves out the same runs on
    every host.

    F4 ended the bound at the first failed run again. A request's first failing run again is most
    often its q = 0 point's (the zero-flow tie, slice C's round-off guard) or a limit point's own
    status-logic case, and in the measured sets the next one converges and carries the curve
    (F4-F1's design: slice A's family networks beside a plugged gate, 1,564 to 1,604 points
    recovered of 15,662; F4's combs, every head that running again everywhere gives). Its price:
    where every run again fails, two are paid instead of one (the comb of 100 gates); where they
    alternate, failing and converging, every one runs, and a request can reach its 45 s budget
    where F4 answered fewer points sooner (Haswell's kernel: a comb of 3 nearly closed gates
    before an assigned flow, 15 components, about 30 s a request where F4 took 1 s; a comb of 2
    gates beside a chain of 600 open valves, the whole 45 s); a point's held-open states, which
    the bound does not count, run again until one of them fails so once the bound has ended,
    and each of them before (one per held set: each FCV across the cut, and both cuts' together);
    and a later solve whose own run again would converge keeps its first run's answer where,
    before it, the failures outnumbered the convergences by two (one point of slice A's family
    networks beside a plugged gate; F4's combs before a plug where two failing points come before
    the first converging one, a bare call keeping none of the heads it kept unbounded: the review
    of F4-F1, F-1; docs/proposals/solver-limits.md §7 and §10, F4-F1)."""

    scope: RerunScope = "request"
    """An API request's bound, or one call's outside any (``RerunScope``); the words say which."""
    ended: BridgeRerun | None = None
    """How the run again that ended the bound ended; None while it has not ended."""
    failed: int = 0
    """The 'answer' solves whose run again ended without a converged answer that stands."""
    converged: int = 0
    """The 'answer' solves whose run again converged, its answer standing."""
    left_out: int = 0
    """The 'answer' and 'aside' solves that took no run again because ``ended`` was set."""

    def count(self, outcome: BridgeRerun) -> None:
        """An 'answer' solve's run again ended so: counted, ending the bound where its failures
        now outnumber its convergences by two, or at once where it ran out of time."""
        if outcome == "converged":
            self.converged += 1
            return
        self.failed += 1
        if self.ended is None and (outcome == "out_of_time" or self.failed > self.converged + 1):
            self.ended = outcome


_reruns: ContextVar[RerunBound | None] = ContextVar("rerun_bound", default=None)


@contextmanager
def rerun_bound(scope: RerunScope = "request") -> Iterator[RerunBound]:
    """The solves run inside share one ``RerunBound``: an API request's (``workers.run_solve``
    enters it once per request, beside its time budget), or, outside any, one call's
    (``solve_project``, ``system_curve``, ``pump_groups.group_curve``,
    ``pump_groups.group_system_curve`` and ``goal_seek.goal_seek_case`` enter it as ``scope``
    'call', F4-F1: slice C and F4 set none there, so that a bare curve ran again at every failing
    point, fuzzaf_20279's corpus dump 13.9 s against 3.0 s on ``bcdc71d``). A bound entered inside
    another shares the outer one, so that one request or call is bounded once and a bare call
    answers as the app does. Outside any (a bare ``system_curve_points`` or ``run_outer_loop``)
    every solve runs again where step 4 says."""
    outer = _reruns.get()
    if outer is not None:
        yield outer
        return
    bound = RerunBound(scope)
    token = _reruns.set(bound)
    try:
        yield bound
    finally:
        _reruns.reset(token)


def current_rerun_bound() -> RerunBound | None:
    """The ``RerunBound`` of the request or call the caller runs in; None outside any."""
    return _reruns.get()


def rerun_bound_reason(
    scope: RerunScope, ended: BridgeRerun | None, owner: str = "the", curves: bool = True
) -> str:
    """CLAUDE.md D10: why a bound of ``scope`` that ended so leaves a solve's run again out, from
    ``owner`` ('the', or 'this' in a solve's own methods item) to the code that does it: "the
    request's runs again without a converged answer that stands had come to outnumber those that
    converged by two, after which no solve of the request runs again but …", the solves that
    still may ('finding', ``RerunRole``), named only where the solves of ``scope`` can hold them
    (``curves``: a goal seek's trials solve no system curve, the review of F4-F1, RB-9). "Without a
    converged answer that stands": a run again that converged and does not stand ('unresolved',
    'overflow') counts as a failure, so "did not converge" would be false."""
    if ended == "out_of_time":
        why = f"a run again of {owner} {scope} ran out of its time budget"
    else:
        why = (
            f"{owner} {scope}'s runs again without a converged answer that stands had come to "
            "outnumber those that converged by two"
        )
    still = (
        " but, at a point of a system curve's flow limit or floor, its solves with FCVs held open "
        "until one of them has run again without a converged answer that stands, and a group "
        "system curve's first start at its duty"
        if curves
        else ""
    )
    return f"{why}, after which no solve of the {scope} runs again{still} (status.rerun_bound)"


def rerun_bound_words(bound: RerunBound, left_out: int, solves: str, curves: bool = True) -> str:
    """CLAUDE.md D10: where ``bound`` left the run again out of ``left_out`` of the solves of
    ``solves`` (words naming their owners: 'its points'), and why (``rerun_bound_reason``;
    ``curves`` as there)."""
    why = rerun_bound_reason(bound.scope, bound.ended, curves=curves)
    return (
        f"the run again with bridge steps (method 1.6.7) was left out of {left_out} of {solves}' "
        f"solves, each keeping its first run's answer: {why}"
    )


@dataclass
class OuterLoopResult:
    gga: GgaResult
    states: list[LinkState]
    outer_iterations: int
    inner_iterations: int
    converged: bool
    oscillating_components: list[str]
    """The controls and branches ``message`` names as the cause, at every exit that names any
    (``_outer_loop``'s ``finish``): a cycle's members, those still changing at the outer cap,
    the active controls whose fallbacks the rules return from (a solve still converging
    included), and controls over-controlled or alone feeding assigned flows they cannot pass
    (``_over_control_note``). Not only statuses that oscillate (proposal solver-limits.md §3 D1;
    ``models.results.ConvergenceReport.oscillating_components``)."""
    message: str
    controls: dict[str, Control] = field(default_factory=dict)
    branches: dict[str, BranchTracker] = field(default_factory=dict)
    flags: list[Flag] = field(default_factory=list)
    """Flags raised by the outer loop itself (an unsupported branch flow pattern)."""
    failed_solve: GgaResult | None = None
    """The failed inner solve that ``message`` describes, where it is not ``gga`` (the rules
    keep returning to a state whose solve failed, ``run_outer_loop``): the result reports its
    residuals (proposal vfd-slice2-discharge-pressure.md §2.11.10, fix (a)); None otherwise."""
    held_pumps: dict[str, HeldPump] = field(default_factory=dict)
    """Fixed-speed pumps of a converged solve that run above their shutoff head, EGL_d − EGL_s >
    s²H₀(0) + Htol, held running because their own rule has no state it can keep
    (``_no_fixed_point``; CLAUDE.md D9, a deliberate departure from EPANET 2.2)."""
    searches: dict[str, FirstRunningPoint] = field(default_factory=dict)
    """The fixed-speed pumps whose open state this run started from the first crossing of their
    own head balance at the scanned flows (``_first_running_point``; method 1.6.7), and where."""
    closed_ties: dict[str, float] = field(default_factory=dict)
    """Of ``searches``, the pumps re-opened at the closed tie (``_outer_loop``, the third trigger):
    EGL_d − EGL_s across each, m, as its rule saw it closed, within ``closed_tie_band`` of its
    shutoff head."""
    missed: dict[str, SearchMiss] = field(default_factory=dict)
    """The fixed-speed pumps whose search in this run found no crossing (``_first_running_point``):
    each stays where the run took it without the search."""
    forwarded: tuple[str, ...] = ()
    """The retried pumps this run solved once more from their curve's highest point's flow
    (``_forward_flow``; method 1.6.6), where its retry left them open at zero flow."""
    dropped: tuple[DroppedRun, ...] = ()
    """The runs of ``run_outer_loop``'s chain before this one, in order, that ended without
    converging and that the next run replaced; the counts include their iterations."""
    triggers: dict[str, SearchTrigger] = field(default_factory=dict)
    """Why each pump of ``searches`` and ``missed`` was searched (``SearchTrigger``)."""
    held_divergences: dict[str, GgaResult] = field(default_factory=dict)
    """The active PRVs and PSVs whose active inner solve, in this run, diverged on its held head
    (``gga.NonFiniteLaw`` 'held head') or on an energy balance at the head it holds
    (``gga.NonFiniteBalance`` fixed by it), and the first such solve of each (proposal
    solver-limits.md §5 SB-4; ``_held_head_note``)."""
    bridge_rerun: "BridgeRerun | None" = None
    """Where the runs were due to run again with bridge steps (``run_outer_loop``, step 4;
    proposal solver-limits.md §5 SB-1), which answer stands and why, 'left_out' where the
    ``RerunBound`` kept them from it; None where they were not due to (a system curve's point
    outside the window, ``RerunRole`` 'outside', never is)."""
    left_out_by: "tuple[RerunScope, BridgeRerun] | None" = None
    """Where ``bridge_rerun`` is 'left_out', the scope of the bound that left it out and how the
    run again that ended that bound ended, for the words (``rerun_bound_reason``); None
    otherwise."""
    bridge_steps: int = 0
    """The bridge steps taken by the inner solves of the run whose answer stands
    (``gga.BridgeSteps.taken``)."""
    bridge_unresolved: tuple[UnresolvedRule, ...] = ()
    """Where ``bridge_rerun`` is 'unresolved', the status rules of the runs again decided within
    the round-off of the EGLs at their elements' ends (``gga.BridgeSteps.unresolved``)."""
    runs: int = 1
    """The runs of the loop (``_outer_loop``) whose iterations ``outer_iterations`` and
    ``inner_iterations`` count: one pass of ``run_outer_loop``'s steps 1 to 3 (one run, and one
    more for each it replaced, up to three), and, where step 4's runs again are counted too
    (``bridge_rerun`` set, but for 'out_of_time' and 'left_out'), theirs (``rerun_runs``): up to
    six in all. The words say how many (CLAUDE.md D10; the merge review of slices A and C)."""
    rerun_runs: int = 0
    """Of ``runs``, those of step 4's pass, taking bridge steps."""

    @property
    def residual_solve(self) -> GgaResult:
        """The inner solve whose residuals the result reports: the one ``message`` describes."""
        return self.gga if self.failed_solve is None else self.failed_solve


StatusVector = tuple[tuple[str, str], ...]


def _vector(controls: dict[str, Control], branches: dict[str, BranchTracker]) -> StatusVector:
    return tuple(
        [(cid, c.status.value) for cid, c in sorted(controls.items())]
        + [
            (bid, b.solution.pattern + (f" ({b.dead_leg} held at zero flow)" if b.dead_leg else ""))
            for bid, b in sorted(branches.items())
        ]
    )


def _cycle_members(history: list[StatusVector], start: int) -> list[str]:
    """Elements whose status or pattern differs somewhere in history[start:]."""
    cycle = history[start:]
    members: set[str] = set()
    for vectors in zip(*cycle, strict=True):
        if len({v[1] for v in vectors}) > 1:
            members.add(vectors[0][0])
    return sorted(members)


def _changed_together(cycle: list[StatusVector], controls: dict[str, Control]) -> bool:
    """Whether a step of the cycle changed several pump and valve statuses at once."""
    return any(
        sum(1 for (cid, s), (_, t) in zip(a, b, strict=True) if cid in controls and s != t) > 1
        for a, b in itertools.pairwise(cycle)
    )


def run_outer_loop(
    built: BuiltNetwork,
    *,
    tolerance: float,
    max_iterations: int,
    forced_flows: Mapping[str, float] | None = None,
    warm: "OuterLoopResult | None" = None,
    open_valves: bool = False,
    held_open: Collection[str] = (),
    forced_links: Mapping[int, float] | None = None,
    search: bool = True,
    bridges: BridgeSteps | None = None,
    rerun: RerunRole = "answer",
) -> OuterLoopResult:
    """The outer loop (module docstring). ``forced_flows``: pump id -> flow, m³/s, for a
    system-curve solve: each such pump is replaced by a fixed flow (design §13) and takes no
    part in the status rules; every other element follows its rules as in a normal solve.
    ``forced_links``: link index -> flow, m³/s, for links that are no element's (a pump
    station's virtual link, CLAUDE.md D21), fixed likewise (``link_states``).
    ``warm``: a converged solve of the same network to start from (``_warm_start``).
    ``open_valves``: active control valves start open; ``held_open``: these control valves are
    held open, out of the rules (``initial_controls``). ``search``: False to take no search for
    a first crossing (``_first_running_point``), the loop of 1.6.6; the search's own solves at
    fixed flows run so, and searches never nest. ``bridges``: None for steps 1 to 4 below; given,
    steps 1 to 3 alone, every inner solve taking bridge steps or not as it says and recording
    those it meets in it (``gga.BridgeSteps``): the search's solves at fixed flows run so, with a
    record of their own whose counts alone join it (``_first_running_point``), and a step 4 never
    nests.

    The runs, in order (proposal solver-limits.md §4 and §5; every run's Newton iterations count,
    the search's solves at fixed flows included, every inner solve run being counted, review H2):
    1. the loop with the search (method 1.6.7): a retried pump, one converged open at zero flow,
       or one converged closed at the tie within its band, starts from the first crossing of its
       own head balance at the scanned flows (``_outer_loop``);
    2. where a search found a crossing and that run ended without converging, the loop with no
       search, exactly 1.6.6's, whose answer stands: a search replaces where a pump starts, and
       never a converged answer of 1.6.6 by none;
    3. where that loop solved a retried pump once more from its curve's highest point's flow
       (``_forward_flow``; method 1.6.6) and then ended without converging, the loop without that
       step either, exactly as on 1.6.5, whose answer stands;
    4. where steps 1 to 3 end without converging and an inner solve of theirs met a singular
       Newton step on which a bridge step was available (``gga.bridge_step``; method 1.6.7,
       proposal solver-limits.md §5 SB-1), steps 1 to 3 again, every inner solve taking bridge
       steps (``_bridge_rerun``). Last, so that steps 1 to 3 without it are the path of every
       solve that converges without it, bit for bit, and it runs only where they fail; around
       all three, so that the search and 1.6.6's and 1.6.5's fallbacks act on the network with
       its bridges solved, as on any other. Not where ``rerun`` is 'outside' (a system curve's
       point below the floor or beyond the limit, which no steady state carries: the answer of
       steps 1 to 3 stands, ``bridge_rerun`` None, F4-F1); nor, for an 'answer' solve, inside a
       ``RerunBound`` that has ended (its runs again without a converged answer that stands
       outnumbering those that converged by two, or one out of time): there the answer of steps
       1 to 3 stands, its ``bridge_rerun`` 'left_out' (the slice's review, F4, and F4-F1), nor,
       there, for an 'aside' one (a group system curve's case and duty solves, a point's held-open
       solves after one that failed so: the review of F4-F1). A 'finding' solve runs again
       whatever the bound, and only an 'answer' solve counts (``RerunRole``).
    A run in which no search found a crossing is the 1.6.6 loop's own (its forced solves leave
    nothing behind but their counts, the bridge steps' counts among them: since the merge review of
    slices A and C, finding 2, no round-off record), so step 2 is taken only after one that did.
    The answer records each run of steps 1 to 3 it replaced (``OuterLoopResult.dropped``), with
    its own counts and words, so that the trace and the methods summary say where the iterations
    went (CLAUDE.md D10); a step 4's other pass is counted and named by
    ``OuterLoopResult.bridge_rerun``, and ``OuterLoopResult.runs`` counts every run of the loop
    the counts include, up to three in each pass. Where the answer
    that stands did not converge, the active PRVs and PSVs its run could not solve active are named
    before its message (``_held_head_note``; SB-4).

    Inside a curve's ``search_allowance`` whose solves at fixed flows are spent, the run takes no
    search (``search`` False), counted in the allowance's ``left_out``; read once per call, so that
    a step 4 searches as the run it repeats did. ``rerun``: what the solve is to the bound on the
    run again (``RerunRole``), given at each call site."""
    allowance = _allowance.get()
    if search and allowance is not None and allowance.spent >= allowance.solves:
        allowance.left_out += 1
        search = False

    def run(
        forwarded: set[str] | None,
        searches: dict[str, FirstRunningPoint] | None,
        spent: tuple[int, int],
        steps: BridgeSteps,
    ) -> OuterLoopResult:
        return _outer_loop(
            built,
            tolerance=tolerance,
            max_iterations=max_iterations,
            forced_flows=forced_flows,
            warm=warm,
            open_valves=open_valves,
            held_open=held_open,
            forced_links=forced_links,
            forwarded=forwarded,
            searches=searches,
            spent=spent,
            bridges=steps,
        )

    def dropped(
        outcome: OuterLoopResult, spent: tuple[int, int], without: Literal["search", "forward step"]
    ) -> DroppedRun:
        return DroppedRun(
            searches=dict(outcome.searches),
            missed=dict(outcome.missed),
            forwarded=outcome.forwarded,
            triggers=dict(outcome.triggers),
            without=without,
            outer_iterations=outcome.outer_iterations - spent[0],
            inner_iterations=outcome.inner_iterations - spent[1],
            message=outcome.message,
        )

    def runs(steps: BridgeSteps, spent: tuple[int, int]) -> OuterLoopResult:
        """Steps 1 to 3, counting from ``spent`` (outer, Newton), with the runs they replaced
        (``OuterLoopResult.dropped``)."""
        found: dict[str, FirstRunningPoint] = {}
        forwarded: set[str] = set()
        replaced: list[DroppedRun] = []
        outcome = run(forwarded, found if search else None, spent, steps)
        if found and not outcome.converged:
            replaced.append(dropped(outcome, spent, "search"))
            spent = (outcome.outer_iterations, outcome.inner_iterations)
            forwarded = set()
            outcome = run(forwarded, None, spent, steps)
        if forwarded and not outcome.converged:
            replaced.append(dropped(outcome, spent, "forward step"))
            outcome = run(None, None, (outcome.outer_iterations, outcome.inner_iterations), steps)
        outcome.dropped = tuple(replaced)
        outcome.runs = 1 + len(replaced)
        return replace(outcome, bridge_steps=steps.taken) if steps.taken else outcome

    if bridges is not None:
        return runs(bridges, (0, 0))
    first_steps = BridgeSteps(take=False)
    first = runs(first_steps, (0, 0))
    if first.converged or not first_steps.available or rerun == "outside":
        return _held_head_note(built, first)
    bound = _reruns.get()
    if bound is not None and bound.ended is not None and rerun in ("answer", "aside"):
        bound.left_out += 1
        by = (bound.scope, bound.ended)
        return _held_head_note(built, replace(first, bridge_rerun="left_out", left_out_by=by))
    outcome = _bridge_rerun(built, first, runs)
    if bound is not None and rerun == "answer" and outcome.bridge_rerun is not None:
        bound.count(outcome.bridge_rerun)
    return _held_head_note(built, outcome)


def _bridge_rerun(
    built: BuiltNetwork,
    first: OuterLoopResult,
    runs: Callable[[BridgeSteps, tuple[int, int]], OuterLoopResult],
) -> OuterLoopResult:
    """Step 4 of ``run_outer_loop`` (proposal solver-limits.md §5 SB-1, with the design review's
    changes and the slice's review's): the runs again, every inner solve taking bridge steps,
    their counts after the first's. Which answer stands (``OuterLoopResult.bridge_rerun``):
    - theirs where they converge;
    - theirs where they do not, the first ended on a singular step (``_ends_singular``), and
      they end for another reason, not on an inner solve that failed (``_ends_failed``): no
      steady state carrying an assigned flow, controls over-controlled, statuses that
      oscillate. That ending is the status rules' own, as 1.6.6's loop ends where no singular
      step stops it, and as reliable as that loop: with no steady state beyond a nearly closed
      valve, a check valve facing the wrong way or an active PSV there, the first run blames the
      valve, which isolating would not mend, and theirs says that no reservoir reaches the
      assigned flow and what closes it off (the design review's change 1). The loop can end on a
      false "no steady state" where a control was closed by its failed-solve fallback
      (``_open_bad_valves``), as 1.6.6's does: two PRVs in series before nearly closed valves
      (the slice's review, C2-2: its fuzz seed 610 as listed, whose reversed listing converges
      with the first PRV active and the second open, a state every rule keeps; 1.6.6 itself ends
      so at the third valve's Cv 3e-5, in both listings);
    - but neither of those where a status rule of theirs was decided within the round-off of the
      EGLs at its element's ends (``gga.BridgeSteps.unresolved``, ``_note_unresolved``; the
      slice's review, F1 and F2): beyond a nearly closed valve the EGLs reach 1e16 m and more, a
      check valve's head difference is lost in them, and its rule closed it there, giving a
      converged answer with the wrong flow split and reasons ("no reservoir … reaches …",
      "statuses oscillate …") where a steady state with it open exists. The first's answer
      stands ('unresolved'), the rules named in the methods summary;
    - nor a converged answer whose EGLs give a static pressure, or a difference of two, that is
      not a finite number (``_pressures_finite``; the slice's review, F3): its pressures would be
      reported as '-inf Pa' and null. The first's answer stands ('overflow');
    - otherwise the first's, its message bit for bit, its counts those of both (review H2):
      where they too end on an inner solve that failed (a singular step that no bridge step
      reaches, as two nearly closed valves in parallel into one dead part, a 2-edge cut; or their
      own iterate running away, as ``plugged_branch`` at c = 1e240 and 1e274 s²/m⁵ does, to
      flows of 9.0e186 and 9.4e220 m³/s in its pipes), the singular step the first names,
      lost weights and all, is the cause found, and a divergence of the bridged iteration would
      blame a pipe.
    The network's branch laws are those of the run whose answer stands (``_set_laws``).

    The request's time budget (D10, 45 s; ``budget.py``): the solver checks it at every outer and
    Newton iteration, so a re-run that reaches the deadline stops at its next check, and the
    first's not-converged answer stands as it is, with its own counts (the re-run's iterations
    are not counted: they are lost with the exception), never a deadline error in its place: a
    solve's own result is unchanged. Its time still comes out of the request's budget, so later
    work of the same request (a system curve's further points, a goal seek's further trials, a
    pump group's further curves) can reach the deadline sooner and be reported as not computed,
    as any work past the deadline is. Within one API request (or one call outside a request),
    solves run again only until its runs again without a converged answer that stands outnumber
    those that converged by two, or one runs out of time (``RerunBound``; the slice's review, F4:
    a comb of 100 nearly closed gates behind one, 306 components, ran again at each of its
    /system-curve's 41 points, 0.38 s on 1.6.6, and ran out of the whole 45 s, 25 or 26 of its
    points not computed; F4-F1). Only failing solves with a bridgeable singular step re-run (6 of
    the 9,000 fuzz seeds with SkylakeX's OpenBLAS kernel, 5 with Haswell's, in the measurement);
    a client that has gone still cancels it (SolveCancelledError is not caught)."""
    steps = BridgeSteps(take=True)
    try:
        again = runs(steps, (first.outer_iterations, first.inner_iterations))
    except SolveDeadlineError:
        _restore_laws(built, first)
        return replace(first, bridge_rerun="out_of_time")
    outcome: BridgeRerun = "first_stands"
    total, of_again = first.runs + again.runs, again.runs  # every run counted
    if again.converged or (_ends_singular(first) and not _ends_failed(again)):
        if steps.unresolved:
            outcome = "unresolved"
        elif not again.converged:
            return replace(again, bridge_rerun="its_reason", runs=total, rerun_runs=of_again)
        elif _pressures_finite(built, again):
            return replace(again, bridge_rerun="converged", runs=total, rerun_runs=of_again)
        else:
            outcome = "overflow"
    _restore_laws(built, first)
    return replace(
        first,
        outer_iterations=again.outer_iterations,
        inner_iterations=again.inner_iterations,
        bridge_rerun=outcome,
        bridge_unresolved=tuple(steps.unresolved) if outcome == "unresolved" else (),
        runs=total,
        rerun_runs=of_again,
    )


def _pressures_finite(built: BuiltNetwork, outcome: OuterLoopResult) -> bool:
    """Whether every total pressure ρ g (H − z) that the EGLs H of ``outcome``'s answer give at
    the network's nodes with a head (NaN: closed off), and the difference of the largest and
    the least, is a finite number (the slice's review, F3). Not so, the result would report its
    nodes' pressures and a valve's pressure drop as '-inf Pa' in words and null for the declared
    numbers: an EGL of −1e306 m in water (c = 1e306 s²/m⁵ before 1 m³/s out) is finite, ρ g times
    it is not. Every static pressure is ρ g (H − z) less the port's dynamic pressure, finite at
    the flows of a converged answer."""
    heads = np.asarray(outcome.gga.heads, dtype=np.float64)
    known = ~np.isnan(heads)
    if not np.any(known):
        return True
    z = np.array([node.elevation for node in built.network.nodes], dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore"):
        p = built.fluid.density * built.g * (heads[known] - z[known])
        spread = float(np.max(p)) - float(np.min(p))
    return bool(np.all(np.isfinite(p))) and math.isfinite(spread)


def _ends_singular(outcome: OuterLoopResult) -> bool:
    """Whether the message reports an inner solve stopped on a singular Newton step (``SINGULAR``,
    the solve the result reports)."""
    reported = outcome.residual_solve.message
    return reported.startswith(SINGULAR) and reported in outcome.message


def _ends_failed(outcome: OuterLoopResult) -> bool:
    """Whether the message reports an inner solve that failed (a singular step, a divergence, its
    iteration limit): it quotes the message of the solve the result reports, which did not
    converge. Not where the loop's own rules end it (no steady state carrying an assigned flow,
    over-control, statuses that oscillate), whose inner solve converged or is not quoted."""
    reported = outcome.residual_solve
    return not reported.converged and reported.message in outcome.message


def _restore_laws(built: BuiltNetwork, outcome: OuterLoopResult) -> None:
    """Put back the branch laws of ``outcome``'s trackers in the network (``_set_laws``), where
    a later run changed them and ``outcome``'s answer stands."""
    for tracker in outcome.branches.values():
        _set_laws(built, tracker, tracker.solution)


def _held_head_note(built: BuiltNetwork, outcome: OuterLoopResult) -> OuterLoopResult:
    """Where the answer that stands did not converge, its message with each active PRV or PSV
    named before it whose active inner solve diverged on its held head z + p/(ρ g), or on an
    energy balance at that head, and which the loop left out of that state
    (``OuterLoopResult.held_divergences``; proposal solver-limits.md §5 SB-4, method 1.6.7). The
    cause is the pressure head p/(ρ g) of its setpoint, which overflows at the schema's bounds
    (−1e5 Pa(g) in a fluid below about 5.67e-305 kg/m³, 1e8 Pa(g) below about 5.67e-302 kg/m³),
    or lies at the largest double with the balance at it overflowing (the design review's
    wording: the head, not the density); a valve whose setpoint head is not beyond half the
    largest double is not named (``_setpoint_head_overflows``; the slice's review, C2-3). "PRV
    'V1' could not be solved active: the pressure head p/(ρ g) of its setpoint, p = -100000 Pa(g)
    at ρ = 5e-305 kg/m³, is above the largest floating-point number, 1.79769e+308 m, in
    magnitude, and the solve with it active diverged (that solve's message); the solve ends with
    it closed: " and the message, several such notes joined by "; ". The final reason is
    unchanged after them. Refusal was rejected: such a valve between two reservoirs converges
    with a meaningful answer, and a held head at the largest double is finite. No text prints
    'inf'."""
    if outcome.converged or not outcome.held_divergences:
        return outcome
    notes: list[str] = []
    for cid, failed in sorted(outcome.held_divergences.items()):
        control = outcome.controls.get(cid)
        if control is None or control.status is Status.ACTIVE:
            continue
        valve = built.valves[cid].component
        assert isinstance(valve, ControlValve)
        notes.append(
            f"{valve.valve_type.upper()} '{cid}' could not be solved active: "
            f"{setpoint_head_words(built, valve)}, and the solve with it active diverged "
            f"({failed.message}); the solve ends with it {control.status.value}"
        )
    if not notes:
        return outcome
    return replace(outcome, message="; ".join(notes) + ": " + outcome.message)


def setpoint_head_words(built: BuiltNetwork, valve: ControlValve) -> str:
    """The pressure head p/(ρ g) of a PRV's or PSV's setpoint, the term of its held head
    z + p/(ρ g) + v²/(2g) (``active_state``) that overflows at the schema's bounds, in words
    (proposal solver-limits.md §5 SB-4; ``_held_head_note`` and the trace): "the pressure head
    p/(ρ g) of its setpoint, p = -100000 Pa(g) at ρ = 5e-305 kg/m³, is above the largest
    floating-point number, 1.79769e+308 m, in magnitude", or "…, is -1.79769e+308 m" where it is
    a finite number. No text prints 'inf'."""
    density = built.fluid.density
    head = valve.setpoint / (density * built.g)
    size = (
        f"is {head:.6g} m"
        if math.isfinite(head)
        else "is above the largest floating-point number, "
        f"{float(np.finfo(np.float64).max):.6g} m, in magnitude"
    )
    return (
        f"the pressure head p/(ρ g) of its setpoint, p = {valve.setpoint:g} Pa(g) at "
        f"ρ = {density:g} kg/m³, {size}"
    )


def _held_heads_diverged(
    built: BuiltNetwork, controls: dict[str, Control], result: GgaResult
) -> list[str]:
    """The active PRVs and PSVs of a failed inner solve that diverged on the head each holds: its
    held head not a finite number (``gga.NonFiniteLaw`` 'held head'), or an energy balance at
    the head it holds not one (``gga.NonFiniteBalance``, fixed by it), where the pressure head
    of its setpoint can be why (``_setpoint_head_overflows``); each once, in the order the solve
    names them (proposal solver-limits.md §5 SB-4; ``_held_head_note``)."""
    named = [x.element_id for x in result.nonfinite_laws if x.value == "held head"]
    named += [
        holder
        for x in result.nonfinite_balances
        for holder in (x.start_holder, x.end_holder)
        if holder is not None
    ]
    found: list[str] = []
    for cid in named:
        data = built.valves.get(cid)
        control = controls.get(cid)
        if (
            cid not in found
            and data is not None
            and isinstance(data.component, ControlValve)
            and data.component.valve_type in ("prv", "psv")
            and control is not None
            and control.status is Status.ACTIVE
            and _setpoint_head_overflows(built, data.component)
        ):
            found.append(cid)
    return found


def _setpoint_head_overflows(built: BuiltNetwork, valve: ControlValve) -> bool:
    """Whether the pressure head p/(ρ g) of a PRV's or PSV's setpoint can itself be why its held
    head z + p/(ρ g) + v²/(2g), or an energy balance at that head, is not a finite number: it is
    not one, or it exceeds half the largest double in magnitude (the slice's review, C2-3 and
    F5). |a − b| ≤ |a| + |b|, so a sum or difference of two heads overflows only if one of them
    exceeds half the largest double; below that, the overflow came from another term, the
    velocity head v²/(2g) at a flow that ran away (the review's fuzz seeds 34 and 211, at flows of
    9.3e185 and 1.9e203 m³/s, a PSV at 5.1088 m and a PRV at 20.4352 m, both named before as if
    their setpoint were the cause), and the valve is not named for it. 4a and 4b (not a finite
    number) and 4e (−1.79769e308 m) are named."""
    head = valve.setpoint / (built.fluid.density * built.g)
    return not math.isfinite(head) or abs(head) > float(np.finfo(np.float64).max) / 2.0


def _outer_loop(
    built: BuiltNetwork,
    *,
    tolerance: float,
    max_iterations: int,
    forced_flows: Mapping[str, float] | None,
    warm: "OuterLoopResult | None",
    open_valves: bool,
    held_open: Collection[str],
    forced_links: Mapping[int, float] | None,
    forwarded: set[str] | None,
    spent: tuple[int, int] = (0, 0),
    searches: dict[str, FirstRunningPoint] | None = None,
    bridges: BridgeSteps | None = None,
) -> OuterLoopResult:
    """``run_outer_loop``'s loop. ``bridges``: whether every inner solve of the run, its search's
    solves at fixed flows and closed trials included, takes bridge steps, and the run's record
    (``gga.BridgeSteps``; proposal solver-limits.md §5 SB-1), to which its search's solves and its
    closed trials add their counts alone (``_first_running_point``, ``_closed_state_holds``); None
    for neither.
    ``forwarded``: filled with the retried pumps solved once more
    from their curve's highest point's flow (``_forward_flow``; method 1.6.6); None to take no
    such step (1.6.5's loop). ``spent``: the outer and Newton iterations of a run before this
    one, which the counts this run reports include. ``searches``: filled with the pumps whose
    open state this run starts from the first crossing of their own head balance
    (``_first_running_point``; method 1.6.7), where it finds one; None to search for none (1.6.6's
    loop). A pump is searched at most once per run, at one of three points (proposal
    solver-limits.md §4, T1 to T3):
    - at a retry (``_no_fixed_point``) of that pump alone, with no pump held in the same step (a
      search there discarded the held pump's start, measured), its open state started from the
      crossing's solution in place of zero flow through it;
    - where the loop would return converged with exactly one open fixed-speed pump on a curve
      that rises at zero flow at |Q| ≤ Qtol, not forced, both its sides reached from a reservoir
      or reference node (``_boundary_head_across``), and no retried pump left there
      (``_forward_flow``'s case): the balance at the tie it does not keep (CLAUDE.md D9), reached
      straight from Newton's start, by the linear solve's last bits (the design review's tie line
      beside a Crane-tee ladder); the loop goes on from the crossing's solution;
    - where the loop would return converged with no such open pump and exactly one closed
      fixed-speed pump on a curve that rises at zero flow, not forced, both its sides reached from
      a reservoir or reference node, whose own rule saw the head across it within the closed
      tie's band of its shutoff head (``_closed_at_tie``): whether that rule re-opened it
      (gain ≤ s²H₀(0)) may have been decided by round-off, the linear solve's last bits (the
      design review's A-2 line splits) or the inputs' doubles (the review of slice A,
      CORRECTNESS-1); it is re-opened, the loop goes on from the crossing's solution, and for the
      rest of the run its rule re-opens it within the band (``closed_ties``, ``_update_controls``'
      ``tied``), so that it is held at its crossing where its rule closes it there by its head. A
      genuine offset above the band keeps CS-2's held-at-no-flow state.
    The pumps of the last two points are counted only with both sides so reached, before the
    'exactly one': a pump in a closed-off section is at no tie and never blocks one that is. The
    first point takes no such test: the retry is 1.6.5's, decided on the pump's own rule having
    closed it on reverse flow in the cycle, so that it carried flow there, and the search only
    chooses where its open state starts, its own solves reading a head only where there is one
    (``_first_running_point``). Measured, every one of the 1,478 searches at a retry in the 1.6.6
    review's families with both kernels had a head across the pump from the fixed heads in the
    solve that decided it.
    Speed-controlled pumps (CLAUDE.md D11) are never searched. ``OuterLoopResult.missed`` and
    ``forwarded`` record the searches that found no crossing and the pumps solved from their
    curve's highest point's flow, and ``triggers`` why each pump was searched (CLAUDE.md D10)."""
    controls = initial_controls(built, forced_flows, open_valves=open_valves, held_open=held_open)
    branches = initial_branches(built)
    forced = dict(forced_flows or {})
    links_forced = dict(forced_links or {})
    flows: FloatArray | None = None
    if warm is not None:
        _warm_start(built, controls, branches, warm)
        flows = np.array(warm.gga.flows, dtype=np.float64)
    states = link_states(built, controls, branches, forced, links_forced)
    history: list[StatusVector] = [_vector(controls, branches)]
    failed: dict[StatusVector, GgaResult] = {}
    """States whose inner solve failed, and how (to fall back again without re-solving)."""
    sequential = False
    """Set once statuses and branch patterns cycle: from then on the status rules wait until
    the branch losses have settled for the current statuses."""
    single = False
    """Set once pump and valve statuses cycle: from then on one status changes per outer
    iteration (``_one_change``)."""
    tried: set[StatusVector] = set()
    """States reached before single-change mode, avoided by it where it can."""
    splits: list[tuple[dict[str, Status], dict[str, Status]]] = []
    """Single-change mode: the statuses at each state where the rules asked for several
    changes, and the statuses asked for (``_backtrack``)."""
    restarts = 0
    inner = spent[1]
    result: GgaResult | None = None
    held_pumps: set[str] = set()
    """Fixed-speed pumps held running above their shutoff head (``_no_fixed_point``)."""
    released_pumps: set[str] = set()
    """Pumps whose hold was released because their closed state holds (``_closed_state_holds``):
    never held again, so that the loop ends."""
    retried: set[str] = set()
    """Pumps whose open state was solved again from zero flow through them (``_no_fixed_point``)."""
    retry_words: tuple[str, list[str]] | None = None
    """The report of the oscillation a retried open state came from, while its solve is pending:
    where that solve fails, the oscillation stands."""
    pump_tests: dict[StatusVector, dict[str, PumpTest]] = {}
    """The fixed-speed pump tests of each state's latest solve (``_update_controls``)."""
    state_flows: dict[StatusVector, FloatArray] = {}
    """The flows of each state's latest converged solve."""
    searched: dict[str, FirstRunningPoint | None] = {}
    """Every pump searched in this run and what its search found (``_first_running_point``)."""
    missed: dict[str, SearchMiss] = {}
    """The pumps whose search in this run found no crossing (``OuterLoopResult.missed``)."""
    closed_ties: dict[str, float] = {}
    """The pumps this run re-opened at the closed tie, and the head across each closed
    (``OuterLoopResult.closed_ties``): their rule re-opens them within the band for the rest of
    the run (``_update_controls``' ``tied``)."""
    triggers: dict[str, SearchTrigger] = {}
    """Why each pump this run searched was searched (``OuterLoopResult.triggers``)."""
    held_divergences: dict[str, GgaResult] = {}
    """The active PRVs and PSVs whose active solve diverged on the head they hold
    (``OuterLoopResult.held_divergences``)."""

    def search(pump_id: str, trigger: SearchTrigger) -> FirstRunningPoint | None:
        """The first crossing of the pump's own head balance (``_first_running_point``), its
        Newton iterations counted; a pump searched before in this run gets the same answer
        again, which depends on nothing the run has changed. Its solves at fixed flows set the
        branches' leg laws of the network to their own: those of this run's trackers are put
        back (``_set_laws``), as after a closed trial, so the search leaves only its counts.
        ``trigger`` says why it is searched; its solves at fixed flows are charged to the curve's
        ``search_allowance``, if any."""
        nonlocal inner
        if pump_id in searched:
            return searched[pump_id]
        triggers[pump_id] = trigger
        try:
            outcome, spent_inner = _first_running_point(
                built,
                pump_id,
                forced=forced,
                links_forced=links_forced,
                open_valves=open_valves,
                held_open=held_open,
                tolerance=tolerance,
                max_iterations=max_iterations,
                bridges=bridges,
            )
        finally:
            for tracker in branches.values():
                _set_laws(built, tracker, tracker.solution)
        inner += spent_inner
        allowance = _allowance.get()
        if allowance is not None:
            allowance.spent += outcome.solves
        found = outcome if isinstance(outcome, FirstRunningPoint) else None
        searched[pump_id] = found
        if isinstance(outcome, SearchMiss):
            missed[pump_id] = outcome
        if found is not None and searches is not None:
            searches[pump_id] = found
        return found

    def retried_alone(pump_id: str, solve: GgaResult) -> SearchTrigger:
        return SearchTrigger("retry", float(solve.flows[controls[pump_id].link]))

    def zero_flow(pump_id: str, solve: GgaResult) -> SearchTrigger:
        return SearchTrigger("zero_flow", float(solve.flows[controls[pump_id].link]))

    def closed_tie(pump_id: str, solve: GgaResult) -> SearchTrigger:
        return SearchTrigger("closed_tie", float(solve.flows[controls[pump_id].link]))

    def solved_before(changes: dict[str, Status]) -> bool:
        """Whether these status changes lead to a state already solved (``_level_changes``)."""
        saved = {cid: controls[cid].status for cid in changes}
        for cid, status in changes.items():
            controls[cid].status = status
        vector = _vector(controls, branches)
        for cid, status in saved.items():
            controls[cid].status = status
        return vector in history or vector in tried

    def finish(
        outer: int,
        converged: bool,
        message: str,
        oscillating: list[str],
        failed_solve: GgaResult | None = None,
        held: dict[str, HeldPump] | None = None,
    ) -> OuterLoopResult:
        assert result is not None
        _settle_ties(bridges, converged, controls, closed_ties, searched)
        return OuterLoopResult(
            result,
            states,
            outer,
            inner,
            converged,
            oscillating,
            message,
            controls,
            branches,
            failed_solve=failed_solve,
            held_pumps=held or {},
            searches=dict(searches or {}),
            closed_ties=dict(closed_ties),
            missed=dict(missed),
            forwarded=tuple(sorted(forwarded or ())),
            triggers=dict(triggers),
            held_divergences=dict(held_divergences),
        )

    solved_statuses: list[tuple[Status, ...]] = []
    """The pump and valve statuses of every inner solve so far (``_update_branch``)."""

    forced_at = {built.pumps[cid].link_index for cid in forced} | set(links_forced)
    """The links that carry a forced flow (``_reopen_shut_in``)."""
    outer = spent[0]
    counted = 0
    """Outer iterations counted against MAX_OUTER_ITERATIONS: every one except those that hold
    or release zero-flow branch legs (``_hold_dead_legs``, ``release_held_legs``). Those
    change the active set of held legs, which is finite (each branch is held at most
    MAX_DEAD_CLOSURES times), so they cannot repeat without end; in a long network they come a
    few legs at a time, and counting them would stop a solve that is still making progress."""
    while counted < MAX_OUTER_ITERATIONS:
        outer += 1
        counted += 1
        check_budget()  # a request's deadline or cancellation (budget.py)
        solved_statuses.append(tuple(c.status for _, c in sorted(controls.items())))
        result = solve_gga(
            built.network,
            states,
            tolerance=tolerance,
            max_iterations=max_iterations,
            initial_flows=flows,
            bridges=bridges,
        )
        inner += result.iterations
        if not result.converged:
            for cid in _held_heads_diverged(built, controls, result):
                held_divergences.setdefault(cid, result)  # SB-4 (``_held_head_note``)
        if not result.converged and retry_words is not None:
            return finish(outer, False, *retry_words)  # the retried open state has no solution
        retry_words = None
        if not result.converged:
            failed[history[-1]] = result
            if (
                restarts < MAX_BRANCH_RESTARTS
                and counted < MAX_OUTER_ITERATIONS
                and any(
                    t.solution.model != "none" or t.dead_leg is not None for t in branches.values()
                )
            ):
                # Branch laws built for another flow pattern (before a status change) can keep
                # Newton from converging: restart them from zero losses, as in the first solve.
                restarts += 1
                for tracker in branches.values():
                    tracker.dead_leg = None
                    tracker.partner = None
                    tracker.held_step = None
                    _apply(built, tracker, initial_solution())
                    tracker.history.clear()
                history = [_vector(controls, branches)]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = None
                continue
            opened = (
                _open_bad_valves(built, controls, branches, history, result)
                if counted < MAX_OUTER_ITERATIONS
                else None
            )
            if (
                counted < MAX_OUTER_ITERATIONS
                and (opened is None or not opened[0])
                and (
                    ids := _reopen_shut_in(
                        built, controls, branches, states, history, result, forced_at
                    )
                )
            ):
                opened = True, ids
            if opened is None:
                note, named = _over_control_note(built, controls, states, [])
                # No control is active (below the outer cap, the only reason for None): where
                # the solve stopped at its iteration limit still converging, the words say so
                # (proposal loose-ends.md §3 CS-3), unless the message also says that no steady
                # state exists (``_converging``, as below); at the cap they stay the solve's own.
                # Where status rules govern elements, the words name the statuses reached
                # (``_ruled``; proposal solver-limits.md §3 D4b), and where the loop updates
                # crane-model branches' losses (``branches``, ``initial_branches``), the branch
                # losses reached (the review of slice D, finding D4b-branch-updates).
                decline = _converging(result, note) if counted < MAX_OUTER_ITERATIONS else None
                tail = (
                    "; "
                    + _converging_words(
                        decline, "", statuses=_ruled(controls), branch_losses=bool(branches)
                    )
                    if decline is not None
                    else ""
                )
                return finish(outer, False, note + result.message + tail, named)
            if not opened[0]:
                members = opened[1]
                what = (
                    "opening or closing the active control valves"
                    if _active_controls(controls, members) == "control valves"
                    else "taking the active controls out of their active states"
                )
                note, named = _over_control_note(built, controls, states, members)
                return finish(
                    outer,
                    False,
                    note
                    + f"{result.message}; {what} ({', '.join(members)}) only returns to states "
                    "already solved",
                    named,
                )
            history.append(_vector(controls, branches))
            states = link_states(built, controls, branches, forced, links_forced)
            flows = None  # the failed iterate is no starting point
            continue
        state_flows[history[-1]] = np.asarray(result.flows, dtype=np.float64)
        released = release_held_legs(
            built, branches, result.flows, result.heads, result.disconnected_sections
        )
        free = bool(released)  # an active-set change: not counted (``counted``)
        if free:
            counted -= 1
        steady = next(
            (n for n, s in enumerate(reversed(solved_statuses)) if s != solved_statuses[-1]),
            len(solved_statuses),
        )
        q_scale = float(np.max(np.abs(result.flows), initial=0.0))
        changed = released + [
            bid
            for bid, tracker in branches.items()
            if bid not in released and _update_branch(built, tracker, result.flows, steady, q_scale)
        ]
        before = {cid: c.status for cid, c in controls.items()}
        if not (sequential and changed):
            record: dict[str, PumpTest] = {}
            updates = _update_controls(
                built,
                result,
                controls,
                states,
                solved_before,
                branches,
                held_pumps,
                record,
                closed_ties,
                bridges=bridges,
            )
            pump_tests[history[-1]] = record
            if single and len(set(updates)) > 1:
                splits.append((before, {cid: controls[cid].status for cid in updates}))
                updates = _one_change(controls, branches, before, updates, tried | set(history))
            changed += updates
        if not changed:
            unsupported = sorted(
                bid for bid, b in branches.items() if b.solution.model == "unsupported"
            )
            if unsupported:
                return _unsupported(finish(outer, False, "", []), branches, unsupported)
            over = _over_controlled(built, result, controls, states)
            if over is not None:
                return finish(outer, False, over[0], over[1])
            if result.disconnected_sections:
                note, named, balanced = _assigned_flow_note(built, controls, states)
                if balanced:  # not unique rather than missing: the over-control alone says why
                    return finish(outer, False, note.removesuffix("; "), named)
                report = _disconnected_report(built, result, controls, states)
                return finish(outer, False, note + report, named)
            held: dict[str, HeldPump] = {}
            closing: tuple[str, ClosedTrial] | None = None
            tests = pump_tests.get(history[-1], {})
            for pid in _running_above(built, controls, held_pumps, tests):
                trial = _closed_state_holds(
                    built,
                    controls,
                    branches,
                    pid,
                    held_pumps,
                    forced,
                    links_forced,
                    result.flows,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    tied=closed_ties,
                    bridges=bridges,
                )
                held[pid] = trial.held
                inner += trial.iterations
                if trial.holds:
                    closing = pid, trial
                    break
            if closing is not None:
                # Its closed state holds with every other element's status as solved: EPANET
                # 2.2's rule has a state there, which it keeps (the owner's CS-2 choice, CLAUDE.md
                # D9). The loop goes on from that state, its branch losses as settled there.
                pid, trial = closing
                held_pumps.discard(pid)
                released_pumps.add(pid)
                controls[pid].status = Status.CLOSED
                branches.update(trial.settled)
                history = [_vector(controls, branches)]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(trial.solve.flows, dtype=np.float64)
                continue
            stuck = (
                []
                if forwarded is None
                else [
                    cid
                    for cid in sorted(retried - forwarded)
                    if controls[cid].status is Status.OPEN
                    and abs(float(result.flows[controls[cid].link])) <= QTOL
                ]
            )
            if stuck:
                # A retried pump left open at zero flow: the balance it does not keep, which its
                # retry from zero flow reached by the math library's last bits. Solve once more
                # from its curve's highest point's flow (``_forward_flow``; method 1.6.6).
                assert forwarded is not None
                flows = np.asarray(result.flows, dtype=np.float64).copy()
                for cid in stuck:
                    forwarded.add(cid)
                    flows[controls[cid].link] = _forward_flow(built, cid)
                history = [_vector(controls, branches)]
                continue
            zero = (
                []
                if searches is None
                else [
                    cid
                    for cid, c in sorted(controls.items())
                    if c.kind == "pump"
                    and not c.fixed
                    and cid not in forced
                    and cid not in searched
                    and c.status is Status.OPEN
                    and built.pumps[cid].control is None
                    and _rises_at_zero_flow(built, cid)
                    and abs(float(result.flows[c.link])) <= QTOL
                    and _boundary_head_across(built, result, cid) is not None
                ]
            )
            if (
                len(zero) == 1
                and (found := search(zero[0], zero_flow(zero[0], result))) is not None
            ):
                # An open pump at zero flow on a curve that rises there, with a head across it
                # from the fixed heads: the balance at the tie it does not keep (CLAUDE.md D9),
                # reached straight from Newton's start, by the linear solve's last bits. Go on
                # from its first crossing (method 1.6.7). A pump in a closed-off section is not
                # counted (``_boundary_head_across``), so it never blocks a pump at a tie.
                flows = np.asarray(found.flows, dtype=np.float64).copy()
                history = [_vector(controls, branches)]
                continue
            tie = (
                []
                if searches is None or zero
                else [
                    cid
                    for cid, c in sorted(controls.items())
                    if c.kind == "pump"
                    and not c.fixed
                    and cid not in forced
                    and cid not in searched
                    and c.status is Status.CLOSED
                    and built.pumps[cid].control is None
                    and _rises_at_zero_flow(built, cid)
                    and _closed_at_tie(built, cid, tests.get(cid))
                    and _boundary_head_across(built, result, cid) is not None
                ]
            )
            if len(tie) == 1 and (found := search(tie[0], closed_tie(tie[0], result))) is not None:
                # A closed pump on a curve that rises at zero flow, the head across it within
                # round-off of its shutoff head: whether its rule re-opened it was decided by the
                # linear solve's last bits (the closed tie, proposal solver-limits.md §4 T3).
                # Re-open it and go on from its first crossing (method 1.6.7). For the rest of
                # the run its rule is the tie's (``tied``); in a run taking bridge steps, the
                # round-off record of the test it re-opens it from is settled at the run's end
                # (``_settle_ties``).
                closed_ties[tie[0]] = tests[tie[0]].gain
                controls[tie[0]].status = Status.OPEN
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(found.flows, dtype=np.float64).copy()
                history = [_vector(controls, branches)]
                continue
            _fill_held_pairs(built, branches, result)
            message = f"converged: {inner} Newton iterations in {outer} outer iteration(s)"
            return finish(outer, True, message, [], held=held)
        reversing = {
            bid: leg
            for bid in sorted(set(changed) & set(branches))
            if branches[bid].dead_leg is None
            and branches[bid].dead_closures < MAX_DEAD_CLOSURES
            and (leg := _reversing_leg(branches[bid])) is not None
        }
        if reversing:
            # Legs whose flow has reversed back cycle on their own (``_reversing_leg``): hold
            # them at zero flow now, as a repeated status vector would (below).
            _hold_dead_legs(built, branches, reversing)
            if not free:
                counted -= 1
            history = [_vector(controls, branches)]
            states = link_states(built, controls, branches, forced, links_forced)
            flows = np.asarray(result.flows, dtype=np.float64)
            continue
        vector = _vector(controls, branches)
        if vector in failed:
            # The rules lead back to a state whose solve failed: take the next fallback.
            opened = _open_bad_valves(built, controls, branches, history, failed[vector])
            if opened is None or not opened[0]:
                members = opened[1] if opened is not None else []
                where = (
                    f" ({_active_controls(controls, members)}: {', '.join(members)})"
                    if members
                    else f" (crane-model branches: {_id_list(sorted(branches))})"
                    if branches
                    else ""
                )
                note, named = _over_control_note(built, controls, states, members, equal=False)
                words = _returning_words(failed[vector], where, note)
                return finish(
                    outer,
                    False,
                    f"{note}{failed[vector].message}; {words}",
                    named,
                    failed[vector],  # the solve the message describes, not the last one
                )
            vector = _vector(controls, branches)
        if vector != history[-1] and vector in history[:-1]:
            members = _cycle_members([*history, vector], history.index(vector))
            dead = {
                bid: leg
                for bid in members
                if bid in branches
                and branches[bid].dead_closures < MAX_DEAD_CLOSURES
                and (leg := _flipping_leg(branches[bid])) is not None
            }
            if dead:
                # A leg whose flow keeps reversing sits in the band where neither Crane
                # pattern holds: hold it at zero flow (``_dead_band``) and carry on.
                _hold_dead_legs(built, branches, dead)
                if not free:
                    counted -= 1
                history = [_vector(controls, branches)]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(result.flows, dtype=np.float64)
                continue
            if not sequential and any(m in branches for m in members):
                # A status decided on branch losses of the previous state can flip back and
                # forth; continue with the statuses waiting for the branch losses to settle.
                sequential = True
                history = [history[-1], vector]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(result.flows, dtype=np.float64)
                continue
            proposed = [cid for cid, c in controls.items() if c.status is not before[cid]]
            cycle = [*history[history.index(vector) :], vector]
            if not single and (len(proposed) > 1 or _changed_together(cycle, controls)):
                # Statuses that change together can step over the state that holds them all
                # (a PSV and a pump, each rule reacting to the other's previous state): change
                # one status at a time from now on. When this step changed several, go back to
                # the state just solved first; when only an earlier step of the cycle did, go
                # on into the repeated state, whose changes are split as they come round again.
                single = True
                tried = set(history) | {vector}
                if len(proposed) > 1:
                    splits.append((before, {cid: controls[cid].status for cid in proposed}))
                    _one_change(controls, branches, before, proposed, tried)
                    vector = _vector(controls, branches)
                history = [history[-1], vector]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(result.flows, dtype=np.float64)
                continue
            if single and _backtrack(controls, splits, [*history, *tried, vector], held_pumps):
                # Single-change mode came back to a state: take a change not taken before.
                history.append(_vector(controls, branches))
                states = link_states(built, controls, branches, forced, links_forced)
                flows = np.asarray(result.flows, dtype=np.float64)
                continue
            note, named = _over_control_note(built, controls, states, members)
            words = (
                note + "statuses oscillate between states already solved (components: "
                f"{', '.join(members)}){_range_hint(branches, members)}"
            )
            cycle_states = history[history.index(vector) :]
            hold, retry = _no_fixed_point(
                built,
                cycle_states,
                pump_tests,
                members,
                controls,
                held_pumps,
                released_pumps,
                retried,
            )
            if hold or retry:
                start = np.asarray(result.flows, dtype=np.float64).copy()
                if hold:
                    start = _held_start(built, cycle_states, state_flows, hold, start)
                for cid in hold:
                    controls[cid].status = Status.OPEN
                    held_pumps.add(cid)
                for cid in retry:
                    controls[cid].status = Status.OPEN
                    retried.add(cid)
                    link = controls[cid].link
                    start[link] = max(float(start[link]), 0.0)
                if (
                    searches is not None
                    and len(retry) == 1
                    and not hold
                    and controls[retry[0]].kind == "pump"  # a fixed-speed pump's own balance
                    and (found := search(retry[0], retried_alone(retry[0], result))) is not None
                ):
                    # One pump retried, none held: its open state starts from the first crossing
                    # of its own head balance, not from zero flow through it (method 1.6.7).
                    start = np.asarray(found.flows, dtype=np.float64).copy()
                if retry:
                    retry_words = words, named
                history = [_vector(controls, branches)]
                states = link_states(built, controls, branches, forced, links_forced)
                flows = start
                continue
            return finish(outer, False, words, named)
        if counted >= MAX_OUTER_ITERATIONS:
            last = sorted(set(changed))
            note, named = _over_control_note(built, controls, states, last, equal=False)
            return finish(
                outer,
                False,
                f"{note}statuses or branch losses still changing after {outer} outer "
                f"iterations (last changed: {', '.join(last)}){_range_hint(branches, last)}",
                named,
            )
        history.append(vector)
        states = link_states(built, controls, branches, forced, links_forced)
        flows = np.asarray(result.flows, dtype=np.float64)
    # Reached only when the last outer iteration ended in a fallback (a branch restart, a held
    # leg or sequential mode) that would need another solve.
    note, named = _over_control_note(built, controls, states, [], equal=False)
    return finish(
        outer,
        False,
        f"{note}statuses or branch losses still changing after {outer} outer iterations",
        named,
    )


def _no_fixed_point(
    built: BuiltNetwork,
    cycle: list[StatusVector],
    pump_tests: Mapping[StatusVector, Mapping[str, PumpTest]],
    members: list[str],
    controls: dict[str, Control],
    held: Collection[str],
    released: Collection[str],
    retried: Collection[str],
) -> tuple[list[str], list[str]]:
    """The fixed-speed pumps among a cycle's members whose own rule has no state it can keep
    (CLAUDE.md D9, a deliberate departure from EPANET 2.2; TSD §5.4): (hold, retry).

    EPANET 2.2's pumpstatus closes a running pump whose head exceeds its shutoff head
    s²H₀(0) + Htol (``pump_status``): on its falling curves (EPANET rejects any other, error
    227) no running point lies there. A curve that rises above its shutoff head
    (``PumpCurveModel.highest_point``) can run there, and where the head across it closed, at
    zero flow, is within its shutoff head, its rule re-opens it: open it closes, closed it
    re-opens, and the cycle has a single stable state, running (it starts, its integral check
    rules out reverse flow). With the head across it closed above its shutoff head, closed holds
    and its rule is kept (the owner's CS-2 choice; ``_closed_state_holds``).

    hold: the pumps that, in the cycle, their rule closed by the head test alone, at forward
    flow (Q >= −Qtol) with EGL_d − EGL_s within the curve's highest point s²H₀,max + Htol, and
    re-opened when closed; held open (``held_pump_status``: its head test against s²H₀,max), each
    runs at the one state of the two that holds. A pump closed above its curve's highest point
    (a running point on the end tangent, beyond the curve's points) or on reverse flow is not
    held, nor one held before or whose hold was released (``released``).

    retry: the pumps whose curve rises at zero flow that, in the cycle, their rule closed on
    reverse flow alone and re-opened when closed: a Newton solve from the default start can land
    on a reverse-flow root of the start tangent extended below Q = 0, which a pump that can only
    start forward (the head across it at zero flow within its shutoff head) does not reach. Their
    open state is solved once more (``_outer_loop``), once per pump (``retried``): where the step
    retries one pump and holds none, from the first crossing of its own head balance at the
    scanned flows (``_first_running_point``; method 1.6.7); otherwise, or where that search finds
    no crossing, from zero flow through them, and where that ends with the pump open at zero flow,
    once more from its curve's highest point's flow (``_forward_flow``; method 1.6.6)."""
    hold: list[str] = []
    retry: list[str] = []
    for cid in members:
        control = controls.get(cid)
        if control is None or control.kind != "pump" or control.fixed or cid in held:
            continue
        pump = built.pumps[cid]
        if pump.control is not None:
            continue  # a speed-controlled pump's rules are its own (``flow_pump_status``)
        s = pump.component.speed
        # A state solved while the branch losses settled (sequential mode) applied no status
        # rule, and carries no test: the pump kept its status there, and the states that did
        # apply the rules say what they do (the review of loose ends C, I2-2).
        tests = [t for v in cycle if (t := pump_tests.get(v, {}).get(cid)) is not None]
        peak = pump.curve.highest_point(s)
        by_head = by_reverse = beyond = opens = 0
        for test in tests:
            if test.old is Status.OPEN and test.new is Status.CLOSED:
                if test.q < -QTOL:
                    by_reverse += 1
                elif peak is not None and test.gain <= peak.head + HTOL:
                    by_head += 1
                else:
                    beyond += 1
            elif test.old is Status.CLOSED and test.new is Status.OPEN:
                opens += 1
        if beyond or not opens:
            continue
        if by_head and not by_reverse and cid not in released:
            hold.append(cid)
        elif by_reverse and not by_head and cid not in retried and pump.curve.head(0.0, s)[1] > 0.0:
            retry.append(cid)
    return hold, retry


def _forward_flow(built: BuiltNetwork, pump_id: str) -> float:
    """m³/s: the flow a retried pump that its retry left open at zero flow is solved once more from
    (``run_outer_loop``; method 1.6.6): its curve's highest point's flow s x_peak
    (``PumpCurveModel.highest_point``; a retried pump's curve rises at zero flow, so it has one),
    and zero flow where it has none.

    The retry (``_no_fixed_point``) solves the pump's open state again from zero flow, as on
    1.6.5, which reaches its forward running point where Newton's default start reached a reverse
    root. But where the static head equals the shutoff head (round inputs), zero flow also
    balances such a pump, a balance it does not keep (its head rises from there faster than the
    system's), and Newton's step from zero flow is decided by the last bits of the linear solve,
    which differ between processors' math libraries: on 1.6.5 the two-maxima line at R2 32 m ran
    at 0.0 m³/s with OpenBLAS's AVX2 kernels and at 0.01235 m³/s with the default ones (CI's
    runners split). Only where the retry ends there is the pump started forward; elsewhere the
    retry's answer stands unchanged.

    Since method 1.6.7 a retry of one pump with none held starts from the first crossing of its
    own head balance at the scanned flows (``_first_running_point``), so this step is left for the
    retries that search does not start: two pumps retried at once, one retried beside a hold, one
    whose search found no crossing, and the runs with no search (``run_outer_loop``). From
    s x_peak, where dH/dQ = 0, the GGA Jacobian's floor on a running pump's slope makes Newton's
    first step long, and it can pass the first root (proposal solver-limits.md §4)."""
    pump = built.pumps[pump_id]
    peak = pump.curve.highest_point(pump.component.speed)
    return 0.0 if peak is None else peak.flow


def _rises_at_zero_flow(built: BuiltNetwork, pump_id: str) -> bool:
    """Whether the pump's curve rises at zero flow at its speed, dH/dQ > 0 at Q = 0: zero flow
    can then balance it at its shutoff head, a balance it does not keep (CLAUDE.md D9)."""
    pump = built.pumps[pump_id]
    return pump.curve.head(0.0, pump.component.speed)[1] > 0.0


def _boundary_head_across(built: BuiltNetwork, result: GgaResult, pump_id: str) -> float | None:
    """EGL_d − EGL_s across a pump in the solve ``result``, m, where both its ports reach a
    reservoir or reference node through open elements; None where a port does not: closed off
    (``GgaResult.isolated_nodes``, flagged ISOLATED_SECTION, whose heads are NaN), in a
    disconnected section (unsolved, NaN), or in a floating one (a level that no fixed head sets).

    The second and third triggers of the search (``_outer_loop``) are ties: the head the
    network puts across the pump at zero flow equals its shutoff head s²H₀(0) to round-off. Only
    a pump with this head can be at one. Inside a closed-off section the status rules see the
    zero-flow head differences of the section (``closed_off_sections``), which put exactly
    s²H₀(0) across an open pump there by its own law, not a tie; and the search's solves at fixed
    flows, which start from the initial state, solve another network around it. Measured on the
    1.6.6 review's five families with both kernels (the review of slice A): counted, such a pump
    in the Crane-tee parallels (PA between two tee legs held at zero flow) was searched 39 times.
    10 searches found no crossing, in 13 solves and about 1,000 to 1,300 Newton iterations each,
    the head across PA there 0.49 m above its shutoff head. The other 29 came back to 1.6.6's
    state, 23 of them not to its bits (flows within 1.4e-10 relative, or a PUMP_FLOW_REVERSAL
    flag on PA, which has no result). Not counted, those 23 answers are 1.6.6's bit for bit, no
    other answer changes, and every search at a tie that changed an answer is kept.

    At a tie the head across an open pump at |Q| ≤ Qtol is within its link's energy tolerance of
    s²H₀(Q/s) by the solve's own stop test, so no band about s²H₀(0) is added: every open rising
    pump at zero flow with such a head at a convergence check in those families (106, the 34 at a
    tie and 72 series pumps dead-headed behind a closed one) was within 1.9e-13 m of s²H₀(0),
    against a tolerance of at least 1e-7 m, and a band would remove none of them."""
    net = built.network
    pump = built.pumps[pump_id]
    suction, discharge = net.node_index[pump.suction], net.node_index[pump.discharge]
    floating = set(result.floating_nodes)
    if suction in floating or discharge in floating:
        return None
    head = float(result.heads[discharge] - result.heads[suction])
    return head if math.isfinite(head) else None


def _closed_at_tie(built: BuiltNetwork, pump_id: str, test: PumpTest | None) -> bool:
    """Whether a closed fixed-speed pump's own rule, applied at the latest solve (``test``), saw
    the head across it within the closed tie's band of its shutoff head (``at_closed_tie``). With
    no test its rule saw no head (a side of it closed off or beside a disconnected section,
    re-tested by ``zero_flow_openings`` and ``disconnected_openings``), and it is no tie: in the
    1.6.6 review's families every closed rising pump at convergence with no test (690 over both
    kernels' runs) had no finite head across it either (the T3 measurement). A test made with both
    ports in one closed-off or floating section reads that section's head differences
    (``_update_controls``), not a head from the fixed heads: the trigger also asks for one
    (``_boundary_head_across``)."""
    if test is None:
        return False
    pump = built.pumps[pump_id]
    return at_closed_tie(test.gain, pump.curve.shutoff_head(pump.component.speed))


class _NoHeadError(Exception):
    """A solve of ``_first_running_point`` at a fixed flow has no head across the pump."""


def _first_running_point(
    built: BuiltNetwork,
    pump_id: str,
    *,
    forced: Mapping[str, float],
    links_forced: Mapping[int, float],
    open_valves: bool,
    held_open: Collection[str],
    tolerance: float,
    max_iterations: int,
    bridges: BridgeSteps | None = None,
) -> tuple[FirstRunningPoint | SearchMiss, int]:
    """The first crossing at the scanned flows of a fixed-speed pump's own head balance, its
    open state's start (method 1.6.7; proposal solver-limits.md §4; CLAUDE.md D9: a pump started
    from rest reaches the lowest stable root). Returns (the crossing, or a SearchMiss saying why
    none was found, the Newton iterations of every solve it ran).

    The balance is m(Q) = s² H₀(Q/s) − (EGL_d − EGL_s), its right side from the network solved with
    the pump's flow fixed at Q, as for its system curve (``run_outer_loop`` with ``forced_flows``):
    every other element follows its rules, with the caller's own forced flows, forced links, open
    valves and held-open valves, and with no search (``search=False``), so searches never nest; each
    takes bridge steps as the calling run does (``bridges``, its record, ``gga.BridgeSteps``; None:
    none taken), so a run again with bridge steps never nests either (proposal solver-limits.md §5
    SB-1). They keep a record of their own, and only its counts join the calling run's, every
    field of ``gga.BridgeSteps`` read so (the merge review of slices A and C, finding 2):
    ``take``, the calling run's; ``available``, the singular steps met on which a bridge step was
    available and not taken, added, since these solves are inner solves of the run and the run
    again is due where any of them met one, as before; ``taken``, added, so that the bridge steps
    the answer's counts include are all named (``OuterLoopResult.bridge_steps``, the methods
    item); ``unresolved``, dropped: a rule decided within round-off in a state solved with the
    pump's flow fixed is a hypothetical state's, not the answer's. The run goes on from the
    crossing's flows (or, with none found, where it was), every rule applied again to its own
    solves, and its final pass's rules are checked in its own record; the crossing only chooses
    where the open state starts. As merged, they shared the run's record: R1 → a gate at Cv 1e-6
    → a check valve → the two-maxima pump at the tie → R2, beside a plugged gate, recorded the
    check valve at the EGLs of −1.1e15 m that the pump's fixed flow put beyond the gate, and its
    run again, converged with or without the search, did not stand. Scan: the flows of the
    curve's points at speed s (after zero flow), with SEARCH_PARTS − 1 more inside each piece
    between points where the curve rises; the first scanned flow with m ≤ 0 closes the bracket,
    its neighbour below opens it. Where the first scanned flow already has m ≤ 0, it is halved
    toward zero flow, at most SEARCH_HALVINGS times, until m > 0. Refine: Brent's method
    (scipy.optimize.brentq, xtol SEARCH_XTOL × s x_last) on the scan's values at the bracket's
    ends, which have the signs that bracket a crossing (a solve from another start converges
    within tolerance, not to the same bits), every further solve started from the solution at the
    bracket's low end (``_warm_start``). Only the first scanned flow is
    solved from the network's initial state: each later scanned flow starts from the solve at the
    flow before it, and each halving from the solve at twice its flow (the review of slice A,
    ADVERSARIAL-1: from the initial state each halving cost about a whole solve, 13 solves' worth
    where zero flow is the balance the pump keeps and every halving has m ≤ 0, and beside a 100-rung
    Crane ladder the request ran out of its 45 s budget).

    A SearchMiss where no scanned flow has m ≤ 0 (no crossing within the curve's points,
    'no_crossing'), where the halvings find no m > 0 ('halvings'), or where a solve at a fixed flow
    has no head ('no_head'): it does not converge, the pump's link is starved, its head is not
    finite, or its sides lie on different free levels (as a system-curve point reads it). Then the
    caller's path of 1.6.6 runs unchanged, and the trace and the methods summary say why the search
    found none (CLAUDE.md D10).

    What it finds is the first crossing at the scanned flows: a stable root and the next,
    unstable, one inside one scanned part leave m > 0 at both its ends, and a later crossing is
    found (the design review's scan-miss line). A certified scan is in Later (§7)."""
    steps = BridgeSteps(take=bridges is not None and bridges.take)
    try:
        return _scan_and_refine(
            built,
            pump_id,
            forced=forced,
            links_forced=links_forced,
            open_valves=open_valves,
            held_open=held_open,
            tolerance=tolerance,
            max_iterations=max_iterations,
            steps=steps,
        )
    finally:
        if bridges is not None:  # its counts alone (above)
            bridges.available += steps.available
            bridges.taken += steps.taken


def _scan_and_refine(
    built: BuiltNetwork,
    pump_id: str,
    *,
    forced: Mapping[str, float],
    links_forced: Mapping[int, float],
    open_valves: bool,
    held_open: Collection[str],
    tolerance: float,
    max_iterations: int,
    steps: BridgeSteps,
) -> tuple[FirstRunningPoint | SearchMiss, int]:
    """``_first_running_point``'s scan and refinement, its solves at fixed flows recording in
    ``steps``, the search's own record."""
    pump = built.pumps[pump_id]
    s = pump.component.speed
    link = pump.link_index
    net = built.network
    suction, discharge = net.node_index[pump.suction], net.node_index[pump.discharge]
    xs = [p.flow * s for p in pump.curve.points.points]
    if xs[0] > 0.0:
        xs = [0.0, *xs]
    grid: list[float] = []
    for x0, x1 in itertools.pairwise(xs):
        parts = SEARCH_PARTS if pump.curve.head(x1, s)[0] > pump.curve.head(x0, s)[0] else 1
        grid += [x0 + (x1 - x0) * j / parts for j in range(1, parts + 1)]
    spent = 0
    solves = 0
    last = 0.0
    """The last fixed flow solved."""

    def evaluate(q: float, warm: OuterLoopResult | None) -> tuple[float, OuterLoopResult]:
        """m(q) and the solve at q, started from ``warm``; _NoHeadError where it has no head."""
        nonlocal spent, solves, last
        last = q
        outer = run_outer_loop(
            built,
            tolerance=tolerance,
            max_iterations=max_iterations,
            forced_flows={**forced, pump_id: q},
            warm=warm,
            open_valves=open_valves,
            held_open=held_open,
            forced_links=links_forced or None,
            search=False,
            bridges=steps,
        )
        spent += outer.inner_iterations
        solves += 1
        if not outer.converged:
            raise _NoHeadError
        gga = outer.gga
        head = float(gga.heads[discharge] - gga.heads[suction])
        floating = {v: i for i, nodes in enumerate(gga.floating_sections) for v in nodes}
        if (
            not math.isfinite(head)
            or link in gga.starved_links
            or floating.get(suction) != floating.get(discharge)
        ):
            raise _NoHeadError
        return pump.curve.head(q, s)[0] - head, outer

    try:
        low: tuple[float, float, OuterLoopResult] | None = None
        high: tuple[float, float, OuterLoopResult] | None = None
        for q in grid:
            value, outer = evaluate(q, None if low is None else low[2])
            if value <= 0.0:
                high = q, value, outer
                break
            low = q, value, outer
        if high is None:
            return SearchMiss("no_crossing", last, solves, spent), spent
        if low is None:  # the first scanned flow is already past a crossing: look nearer zero
            q = high[0]
            for _ in range(SEARCH_HALVINGS):
                q /= 2.0
                value, outer = evaluate(q, high[2])  # from the solve at twice its flow
                if value > 0.0:
                    low = q, value, outer
                    break
                high = q, value, outer
            if low is None:
                return SearchMiss("halvings", last, solves, spent), spent
        warm = low[2]
        known = {low[0]: low[1:], high[0]: high[1:]}
        """The solves at the bracket's ends, whose values have the signs that bracket it."""

        def balance(q: float) -> float:
            if q not in known:
                known[q] = evaluate(q, warm)
            return known[q][0]

        root = float(
            brentq(
                balance,
                low[0],
                high[0],
                xtol=SEARCH_XTOL * xs[-1],
                rtol=4.0 * float(np.finfo(float).eps),
            )
        )
        balance(root)
        outer = known[root][1]
    except _NoHeadError:
        return SearchMiss("no_head", last, solves, spent), spent
    flows = np.asarray(outer.gga.flows, dtype=np.float64).copy()
    return FirstRunningPoint(root, flows, (low[0], high[0]), solves), spent


def _held_start(
    built: BuiltNetwork,
    cycle: list[StatusVector],
    state_flows: Mapping[StatusVector, FloatArray],
    hold: list[str],
    latest: FloatArray,
) -> FloatArray:
    """The start of the held state's solve (``_no_fixed_point``): the flows of the cycle's latest
    state in which every pump held now ran, the running point its solve found. Where no state
    of the cycle had them all running (two pumps in parallel, each closed while the other ran),
    the latest solve's flows with each held pump's flow taken from the latest state in which it
    ran: from a pump at zero flow, Newton can reach a root on its curve's extensions, reverse
    flow down the start tangent or flow beyond its last point, which the held rules reject (the
    review of loose ends C, I2-3)."""
    solved = [v for v in reversed(cycle) if v in state_flows]
    for v in solved:
        statuses = dict(v)
        if all(statuses.get(cid) == Status.OPEN.value for cid in hold):
            return state_flows[v].copy()
    start = latest.copy()
    for cid in hold:
        link = built.pumps[cid].link_index
        ran = next((v for v in solved if dict(v).get(cid) == Status.OPEN.value), None)
        if ran is not None:
            start[link] = state_flows[ran][link]
    return start


def _running_above(
    built: BuiltNetwork,
    controls: dict[str, Control],
    held: Collection[str],
    tests: Mapping[str, PumpTest],
) -> list[str]:
    """The held pumps (``_no_fixed_point``) that run, at the latest solve, above their shutoff
    head, EGL_d − EGL_s > s²H₀(0) + Htol: there they depart from EPANET 2.2's rule. A held pump
    whose head has fallen within its shutoff head runs by that rule itself."""
    above: list[str] = []
    for cid in sorted(held):
        test = tests.get(cid)
        if controls[cid].status is not Status.OPEN or test is None:
            continue
        pump = built.pumps[cid]
        if test.gain > pump.curve.shutoff_head(pump.component.speed) + HTOL:
            above.append(cid)
    return above


def _closed_state_holds(
    built: BuiltNetwork,
    controls: dict[str, Control],
    branches: dict[str, BranchTracker],
    pump_id: str,
    held: Collection[str],
    forced: Mapping[str, float],
    forced_links: Mapping[int, float],
    flows: FloatArray,
    *,
    tolerance: float,
    max_iterations: int,
    tied: Collection[str] = (),
    bridges: BridgeSteps | None = None,
) -> ClosedTrial:
    """Whether a pump held running above its shutoff head (``_no_fixed_point``) could stay
    closed instead, with every other element in its final status: the network solved with it
    closed, from ``flows``, the crane-model branches' losses updated for that state and the
    network solved again until no branch changes (``_update_branch``, as the outer loop would,
    on copies of the trackers), and every status rule applied there (``_update_controls``; the
    pump's own is ``pump_status``, re-opening it once the head across it at zero flow is within
    s²H₀(0), or the re-tests of ``zero_flow_openings`` and ``disconnected_openings`` where a side
    of it has no head). A tee's losses depend on its flow split, which the pump's closing moves:
    tested with the running state's K values, a closed state can seem to hold that the loop's own
    rules leave once they settle (the review of loose ends C, I2-1). Closed holds where no rule
    changes a status there: then EPANET 2.2's rule has a state, which the solve takes (the
    owner's CS-2 choice). Where another element's rule changes its status (a pump in parallel
    that would run beyond its curve's highest point), that closed state does not hold, and the
    held state, which does, is kept; where a solve fails, or the branches' losses still change
    after MAX_OUTER_ITERATIONS solves, closed is not shown to hold either. ``tied``: the pumps
    re-opened at the closed tie, whose rule re-opens them within its band (``_update_controls``),
    in the trial as in the loop. ``bridges``: the calling run's record; the trial takes bridge steps
    as the run does, with a record of its own whose counts alone join it, as
    ``_first_running_point``'s solves do (method 1.6.8): a rule decided within round-off in the
    trial is a hypothetical state's. Where closed holds the loop goes on from it and applies every
    rule again, in the run's record. Where it does not, the answer is the running state, whose own
    rules the run has recorded; if what turned closed away was itself decided within round-off,
    closed is only not shown to hold, as where its solve fails, and the held state, a steady state
    by its own rules, is kept in the same way (no network was found where the trial alone decides
    so: 246 stations tried in the slice's review).

    Returns the outcome (``ClosedTrial``), with the Newton iterations of all its solves. The
    trial updates only copies of the trackers, but the branch laws it solves with are the
    network's own: where closed holds they are the settled trackers' on return, which the caller
    takes; otherwise, and if the trial raises (a request's deadline), the given trackers' laws
    are put back (``_set_laws``), the trackers untouched."""
    trial = {cid: replace(c) for cid, c in controls.items()}
    trial[pump_id].status = Status.CLOSED
    settled = {bid: replace(t, history=list(t.history)) for bid, t in branches.items()}
    holds = False
    iterations = 0
    steps = None if bridges is None else BridgeSteps(take=bridges.take)
    try:
        start: FloatArray | None = flows
        for solves in range(1, MAX_OUTER_ITERATIONS + 1):
            check_budget()  # a request's deadline or cancellation (budget.py)
            states = link_states(built, trial, settled, forced, forced_links)
            result = solve_gga(
                built.network,
                states,
                tolerance=tolerance,
                max_iterations=max_iterations,
                initial_flows=start,
                bridges=steps,
            )
            iterations += result.iterations
            if not result.converged:
                return ClosedTrial(False, HeldPump(None, False), result, settled, iterations)
            q_scale = float(np.max(np.abs(result.flows), initial=0.0))
            moving = [
                bid
                for bid, tracker in settled.items()
                if _update_branch(built, tracker, result.flows, solves, q_scale)
            ]
            if not moving:
                break
            start = np.asarray(result.flows, dtype=np.float64)
        else:
            unsettled = HeldPump(None, True, unsettled=tuple(sorted(moving)))
            return ClosedTrial(False, unsettled, result, settled, iterations)
        record: dict[str, PumpTest] = {}
        changed = _update_controls(
            built,
            result,
            trial,
            states,
            None,
            settled,
            set(held) - {pump_id},
            record,
            tied,
            bridges=steps,
        )
        test = record.get(pump_id)
        gain = None if test is None else test.gain
        holds = not changed
        outcome = HeldPump(gain, True, tuple(sorted(set(changed))))
        return ClosedTrial(holds, outcome, result, settled, iterations)
    finally:
        if bridges is not None and steps is not None:  # its counts alone (above)
            bridges.available += steps.available
            bridges.taken += steps.taken
        if not holds:  # the held state stands (or the solve stops): its branch laws again
            for tracker in branches.values():
                _set_laws(built, tracker, tracker.solution)


def _warm_start(
    built: BuiltNetwork,
    controls: dict[str, Control],
    branches: dict[str, BranchTracker],
    warm: OuterLoopResult,
) -> None:
    """Start from another solve of the same network (the neighbouring point of a system
    curve): its pump and valve statuses, except those fixed in either solve (a pump that a
    system-curve solve replaces by a fixed flow, statuses set by the user), and its branch
    patterns, K values and held legs. The status rules and branch updates then run as in any
    solve, so the result satisfies the same rules and tolerances; only the starting point,
    and so the Newton and outer iterations needed, differ."""
    for cid, control in controls.items():
        before = warm.controls.get(cid)
        if before is not None and not control.fixed and not before.fixed:
            control.status = before.status
    for bid, tracker in branches.items():
        source = warm.branches.get(bid)
        if source is None:
            continue
        _apply(built, tracker, source.solution)
        tracker.history.clear()
        tracker.dead_leg = source.dead_leg
        tracker.partner = source.partner


def _one_change(
    controls: dict[str, Control],
    branches: dict[str, BranchTracker],
    before: dict[str, Status],
    changed: list[str],
    avoid: set[StatusVector],
) -> list[str]:
    """Keep one of the status changes the rules just made and undo the others (single-change
    mode of ``run_outer_loop``): the first, in component id order, whose new state is not in
    ``avoid``, or the first if every one is. Like an active-set method, each step then solves
    the state the rules ask for one element at a time, and a state that satisfies every rule is
    reached without stepping over it. Returns the id of the element changed."""
    proposed = {cid: controls[cid].status for cid in set(changed)}
    for cid in proposed:
        controls[cid].status = before[cid]
    order = sorted(proposed)
    for cid in order:
        controls[cid].status = proposed[cid]
        if _vector(controls, branches) not in avoid:
            return [cid]
        controls[cid].status = before[cid]
    controls[order[0]].status = proposed[order[0]]
    return [order[0]]


def _backtrack(
    controls: dict[str, Control],
    splits: list[tuple[dict[str, Status], dict[str, Status]]],
    reached: list[StatusVector],
    held: Collection[str] = (),
) -> bool:
    """Single-change mode came back to a state already reached: go back to the latest state
    where the rules asked for several changes (``splits``) and take one of them, in component
    id order, that leads to pump and valve statuses not in ``reached``. False when there is
    none; then nothing changes. A pump held running (``_no_fixed_point``) keeps its current
    status: a split recorded before its hold would close it again, and the hold is a decision
    the rules' cycle made, not one of their steps (the second review of loose ends C, H1: with
    one of two pumps in parallel held, the backtrack closed it, so the other was never held)."""
    seen = {vector[: len(controls)] for vector in reached}
    for before, asked in reversed(splits):
        for cid in sorted(asked):
            if cid in held:
                continue
            statuses = {**before, cid: asked[cid]}
            statuses.update({k: controls[k].status for k in held})
            if tuple((k, statuses[k].value) for k in sorted(statuses)) not in seen:
                for k, status in statuses.items():
                    controls[k].status = status
                return True
    return False


def _range_hint(branches: dict[str, BranchTracker], members: list[str]) -> str:
    """A note for a non-convergence message naming the branches in it whose Crane correlation
    is applied outside its range (where a consistent flow split need not exist)."""
    outside = [
        bid
        for bid in members
        if bid in branches
        and any(s.range_notes for s in (branches[bid].solution, *branches[bid].history[-2:]))
    ]
    if not outside:
        return ""
    return (
        f"; branches {_id_list(outside)} use the Crane correlation outside its range (unequal "
        "run pipes, a branch larger than the run, or a lateral against its orientation), where "
        "its patterns need not admit a consistent flow split: use equal run pipes, or lossModel "
        "'ideal' for them"
    )


def _id_list(ids: list[str], limit: int = 10) -> str:
    """Ids for a message, at most ``limit`` of them."""
    shown = ", ".join(ids[:limit])
    return shown if len(ids) <= limit else f"{shown} and {len(ids) - limit} more"


def _fill_held_pairs(
    built: BuiltNetwork, branches: dict[str, BranchTracker], result: GgaResult
) -> None:
    """Give the pipe between two held legs its head. With both legs closed the GGA leaves the
    pipe without a fixed head (an isolated part); at zero flow its two ends share one head,
    reported as the middle of the overlap of the two zero-flow bands (``held_pair_head``)."""
    net = built.network
    done: set[str] = set()
    for bid, tracker in sorted(branches.items()):
        if tracker.partner is None or tracker.dead_leg is None or bid in done:
            continue
        other_id, other_port = tracker.partner
        done.update((bid, other_id))
        head = held_pair_head(built, tracker, branches[other_id], result.flows, result.heads)
        if head is None:
            continue
        ends = [
            net.node_index[f"{bid}:{tracker.dead_leg}"],
            net.node_index[f"{other_id}:{other_port}"],
        ]
        conn_id, _ = built.port_connection[f"{bid}:{tracker.dead_leg}"]
        pipe = built.connections[conn_id].link_index
        result.heads[ends] = head
        result.isolated_nodes = [v for v in result.isolated_nodes if v not in ends]
        result.isolated_links = [k for k in result.isolated_links if k != pipe]


def _reopen_shut_in(
    built: BuiltNetwork,
    controls: dict[str, Control],
    branches: dict[str, BranchTracker],
    states: list[LinkState],
    history: list[StatusVector],
    result: GgaResult,
    forced: Collection[int],
) -> list[str]:
    """After an inner solve that failed because a forced flow (one of the links ``forced``: a
    system curve's pump, or a pump station's virtual link) and assigned flows meet in a part that
    no fixed head reaches and do not balance (``GgaResult.undetermined_nodes``), re-open closed
    elements around that part; the ids of those re-opened, [] if none can be (method 1.6.9).

    Such a part has no steady state while its elements stay closed: with a net supply its level
    rises without bound, with a net demand it falls, as a disconnected section's does. Each
    closed element with one port in it that the rules govern is tested at that level, as
    ``disconnected_openings`` tests those around a section whose assigned flows alone do not
    balance (``_runaway_status``): the elements that open are re-opened together, or, where that
    state was already solved (``history``), each alone. To 1.6.8 the solve ended there, so a
    system curve's point whose ways all closed in one pass (two FCVs that both ran in reverse)
    had no head, the network's own operating point among them. A control that holds a flow is no
    forced flow: it leaves its active state (``_open_bad_valves``). So a solve of a network comes
    here only inside a pump's search, whose solves force its flow (``_first_running_point``)."""
    if not result.undetermined_nodes or abs(result.undetermined_imbalance) <= QTOL:
        return []
    if not set(forced) & set(result.undetermined_links):
        return []
    net = built.network
    adjacency: dict[int, list[int]] = {}
    for link, state in zip(net.links, states, strict=True):
        if state.mode is LinkMode.NORMAL:
            adjacency.setdefault(link.start, []).append(link.end)
            adjacency.setdefault(link.end, []).append(link.start)
    part = set(result.undetermined_nodes)
    waiting = list(part)
    while waiting:
        for v in adjacency.get(waiting.pop(), ()):
            if v not in part:
                part.add(v)
                waiting.append(v)
    level = math.inf if result.undetermined_imbalance > 0.0 else -math.inf
    opening: dict[str, Status] = {}
    for cid, control in sorted(controls.items()):
        link = net.links[control.link]
        if control.fixed or control.status is not Status.CLOSED:
            continue
        if (link.start in part) == (link.end in part):
            continue
        h1, h2 = (level if v in part else float(result.heads[v]) for v in (link.start, link.end))
        status = _runaway_status(built, control, h1, h2, result.flows)
        if status is not Status.CLOSED:
            opening[cid] = status
    for ids in [list(opening), *([cid] for cid in opening)] if opening else []:
        for cid in ids:
            controls[cid].status = opening[cid]
        if _vector(controls, branches) not in history:
            return ids
        for cid in ids:
            controls[cid].status = Status.CLOSED
    return []


def _check_changes(
    built: BuiltNetwork, result: GgaResult, active: list[Control]
) -> dict[str, Status]:
    """The states the PRV, PSV and FCV rules give the active valves at a failed solve's early
    iterate (``GgaResult.check_heads``), for those whose rule takes them out of their active
    state: EPANET 2.2 applies these rules at every iteration (hydsolver.c:148-162,
    valvestatus), so a valve whose setting cannot hold (a PRV whose inlet falls below its
    setting, a PSV passing reverse flow) leaves its active state before the iteration
    diverges. Active speed-controlled pumps take the rules A1 and A2 there
    (``flow_pump_status``: maximum or minimum speed)."""
    heads, flows = result.check_heads, result.check_flows
    if heads is None or flows is None:
        return {}
    net = built.network
    out: dict[str, Status] = {}
    for control in active:
        if control.kind == "pump":
            pump = built.pumps[control.component_id]
            assert pump.control is not None  # only a speed-controlled pump is active
            h_s = float(heads[net.node_index[pump.suction]])
            h_d = float(heads[net.node_index[pump.discharge]])
            q = float(flows[control.link])
            if not (math.isfinite(h_s) and math.isfinite(h_d) and math.isfinite(q)):
                continue
            new = controlled_pump_status(Status.ACTIVE, h_d - h_s, q, pump.control)
            if new is not Status.ACTIVE:
                out[control.component_id] = new
            continue
        data = built.valves[control.component_id]
        valve = data.component
        assert isinstance(valve, ControlValve)
        h1 = float(heads[net.node_index[data.inlet]])
        h2 = float(heads[net.node_index[data.outlet]])
        q = float(flows[control.link])
        if not (math.isfinite(h1) and math.isfinite(h2) and math.isfinite(q)):
            continue
        if control.kind == "fcv":
            new = fcv_status(
                Status.ACTIVE, h1, h2, q, valve.setpoint, open_loss(data, valve.setpoint)
            )
        else:
            rule = prv_status if control.kind == "prv" else psv_status
            hset = setpoint_head(built, data, flows)
            new = rule(Status.ACTIVE, h1, h2, hset, open_loss(data, q), q)
        if new is not Status.ACTIVE:
            out[control.component_id] = new
    return out


def _open_bad_valves(
    built: BuiltNetwork,
    controls: dict[str, Control],
    branches: dict[str, BranchTracker],
    history: list[StatusVector],
    result: GgaResult,
) -> tuple[bool, list[str]] | None:
    """After a failed inner solve, take active control valves out of their active state, as
    EPANET 2.2's badvalve does (hydsolver.c:215-265: an active valve whose setting makes the
    equations inconsistent is set to XPRESSURE / XFCV, an open valve, and the solve repeated);
    the status rules then re-activate those that can hold their setpoint.

    Options, the first one leading to a state not yet tried is taken: the states the valve rules
    give at the failed solve's early iterate (``_check_changes``), all together, then each
    alone; open each valve named as undetermined (``undetermined_links``) alone, as EPANET opens
    one; otherwise open all active valves (the failed solve does not say which), then each
    alone. When every open option has been tried, the same with the valves closed: a valve that
    can neither hold its setpoint nor stay open (the rules send it back to the failed state) is
    shut, e.g. a PSV whose inlet stays below its setting with no flow. Returns None if no valve
    is active, (False, ids) if every option returns to a state already tried, (True, ids) after
    one.

    Active speed-controlled pumps (CLAUDE.md D11) take part as the valves do: open means
    maximum speed. Between the open and the closed options, the options with a pump are tried
    again with their pumps at minimum speed (their valves stay active); options without a pump
    have no such step, so a network without speed-controlled pumps takes exactly the options
    above, in the same order.
    """
    active = [c for c in controls.values() if c.status is Status.ACTIVE and not c.fixed]
    if not active:
        return None
    checked = _check_changes(built, result, active)
    by_rule = [sorted(checked)] + ([[cid] for cid in sorted(checked)] if len(checked) > 1 else [])
    for ids in by_rule if checked else []:
        for cid in ids:
            controls[cid].status = checked[cid]
        if _vector(controls, branches) not in history:
            return True, ids
        for cid in ids:
            controls[cid].status = Status.ACTIVE
    named = [c for c in active if c.link in result.undetermined_links]
    singles: list[list[Control]] = [[c] for c in (named or active)]
    groups = singles if named else [active, *singles] if len(active) > 1 else [active]
    for new_status in (Status.OPEN, Status.MIN_SPEED, Status.CLOSED):
        for option in groups:
            changed = (
                [c for c in option if c.kind == "pump"]
                if new_status is Status.MIN_SPEED
                else option
            )
            if not changed:
                continue  # no pump in the option: no minimum-speed step
            for control in changed:
                control.status = new_status
            if _vector(controls, branches) not in history:
                return True, sorted(c.component_id for c in changed)
            for control in changed:
                control.status = Status.ACTIVE
    return False, sorted(c.component_id for c in (named or active))


def _converging(solve: GgaResult, note: str) -> SteadyDecline | None:
    """The decline that the words on a failed solve report (``_converging_words``): the solve's
    ``GgaResult.still_converging``, but None where the same message says that no steady state
    exists or that controls are over-controlled, which more iterations cannot change (proposal
    loose-ends.md §3 CS-3): a note from ``_over_control_note`` (``note``: assigned-flow nodes fed
    only through a control that cannot pass their flow, or controls over-controlled), or a part
    of the network left out with no steady state (``GgaResult.disconnected_sections``, whose part
    of the solve's message says so). A solve stopped at its iteration limit has no other such
    part: its message is ``_solve_gga``'s "not converged after …" and that part alone."""
    if note or solve.disconnected_sections:
        return None
    return solve.still_converging


def _returning_words(failed: GgaResult, where: str, note: str) -> str:
    """Why the outer loop stops at a state whose inner solve failed and to which the status and
    branch-loss updates keep returning (``run_outer_loop``), after the failed solve's message;
    ``where``: the elements its fallbacks changed, as " (control valves: V)", or ""; ``note``:
    the note the message starts with (``_over_control_note``), or "".

    Where that solve stopped at its iteration limit while still converging steadily
    (``GgaResult.still_converging``, ``gga.steady_decline``), the returning is not a cycle of
    statuses: the rules lead back to the one state that their solve did not finish (an active
    PRV on a 0.3 m spool into a tank needs 340 iterations, proposal loose-ends.md §3 CS-3).
    The words then say so (``_converging_words``); they never say that the updates keep
    returning. Elsewhere, and where the message says that no steady state exists or that
    controls are over-controlled (``_converging``), the words are as before."""
    decline = _converging(failed, note)
    if decline is None:
        return f"the status and branch-loss updates keep returning to this state{where}"
    return _converging_words(
        decline, f"the status and branch-loss updates lead back to this state{where}"
    )


def _ruled(controls: dict[str, Control]) -> bool:
    """Whether the network has an element whose status its rule decides: a pump, check valve,
    relief valve or control valve whose status the user did not fix (``Control.fixed``; a pump
    a system-curve solve forces is fixed too). Once a solve in the statuses reached converges,
    the rules may change those statuses (proposal solver-limits.md §3 D4b,
    ``_converging_words``), as the branch-loss updates may change the losses of the crane-model
    branches the outer loop updates (``initial_branches``)."""
    return any(not control.fixed for control in controls.values())


def _converging_words(
    decline: SteadyDecline, back: str, *, statuses: bool = False, branch_losses: bool = False
) -> str:
    """The words on an inner solve that stopped at its iteration limit while still converging
    steadily (``gga.steady_decline``; proposal loose-ends.md §3 CS-3), after its message: the
    decline that shows it, its largest flow change's and, where its energy test failed and that
    residual fell steadily too, to a value still above its link's tolerance
    (``SteadyDecline.energies``), its largest energy residual's, saying where the flow change is
    within its stop tolerance already; where each quantity still outside its tolerance falls at a
    steady rate, how many further iterations they would need at those rates
    (``SteadyDecline.further``), naming what the estimate counts (the flow change alone where the
    energy test was met, both, or the energy residual alone where the flow change is within its
    stop) and that the residuals it does not count must also meet their tolerances, and no number
    elsewhere, each window's first and last value printed so that it reads as a fall, and each
    last value it says would reach its tolerance apart from that tolerance (``_window``); then
    ``back`` (the status updates leading back to its state, ``_returning_words``; "" where no
    control is active) and a suggestion to raise Maximum iterations, at most to the schema's
    largest, whatever the estimate: where it goes past that largest value the words say so, and
    still suggest the raise. Where Maximum iterations is that value already, they say so instead.

    With no control active (``back`` ""), only the solve in the statuses and branch losses
    reached is known to be converging. Where the network has elements whose statuses their rules
    decide (``statuses``, ``_ruled``), the words say so, "the solve in the statuses reached", and
    that once it converges the status rules may change those statuses: on assigned-flow fuzz
    seeds 20072 at Maximum iterations 12, 20297 at 11 and 12, 20306 at 11 and 20865 at 11, that
    solve converges with more iterations (in 12 to 18), and the project converges at no limit up
    to 1,000: it ends with no steady state at every limit from 13 (20297) or 12 (20306, 20865) to
    1,000, and 20072 ends at its iteration limit at 13 to 17, with no words that it was still
    converging, and with no steady state from 18 to 1,000 (proposal solver-limits.md §3 D4b;
    measured on 1.6.7 at every limit from 10 to 1,000). Where the outer loop updates the losses
    of crane-model branches (``branch_losses``: its ``branches``, ``initial_branches``), the
    words say "the solve in the branch losses reached", and that once it converges the
    branch-loss updates may change those losses: ``test_m3_solve``'s crane wye with its
    lateral's reservoir at 1,000 m stops at Maximum iterations 11 still converging, and at every
    limit from 12 to 1,000 the wye's update finds a flow pattern with no cited correlation and
    the solve ends unsupported (the review of slice D, finding D4b-branch-updates; with a crane
    tee in its place the network converges from 12, once the updates have changed the tee's
    losses). With both, "the solve in the statuses and branch losses reached", after which the
    status and branch-loss updates may change them. With neither, the words are as before, and
    true: nothing then changes the statuses or the losses."""
    largest = MAX_ITERATIONS_ALLOWED
    changes, further = decline.changes, decline.further
    flow_out = changes[-1] > decline.stop
    ruled = statuses and not back
    losses = branch_losses and not back
    # The window's first and last values print as a fall; a last value that the estimate says
    # would reach its tolerance, and that tolerance, print apart; a flow change within its stop
    # tolerance prints at or below it (``_window``).
    first, last, stop = _window(
        changes[0], changes[-1], decline.stop, apart=flow_out and further is not None
    )
    # What the outer loop may still change once the solve converges, and the words that say so.
    reached, after = {
        (False, False): ("", ""),
        (True, False): (
            " in the statuses reached",
            ", after which the status rules may change those statuses",
        ),
        (False, True): (
            " in the branch losses reached",
            ", after which the branch-loss updates may change those losses",
        ),
        (True, True): (
            " in the statuses and branch losses reached",
            ", after which the status and branch-loss updates may change them",
        ),
    }[(ruled, losses)]
    solve = "the solve of this state" if back else f"the solve{reached}"
    words = (
        f"{solve} was still converging when it reached Maximum iterations ({decline.limit}): its "
        f"largest flow change fell in each of its last {STEADY_DECLINE_ITERATIONS} iterations, "
        f"from {first} m³/s to {last} m³/s, each time to "
        f"{_below_one(_largest_ratio(changes))} or less of the one before"
    )
    if not flow_out:
        words += f", ending within its stop tolerance ({stop} m³/s)"
    energies, energy_tol = decline.energies, decline.energy_tol
    others = (
        "the continuity residual and the other links' energy residuals must also meet their "
        "tolerances"
    )
    if energies is not None and energy_tol is not None:  # both or neither (``SteadyDecline``)
        efirst, elast, etol = _window(
            energies[0], energies[-1], energy_tol, apart=further is not None
        )
        words += (
            ", and its largest energy residual fell in each of them too, from "
            f"{efirst} m to {elast} m, each time to "
            f"{_below_one(_largest_ratio(energies))} or less of the one before"
        )
    if further is not None:
        about = f"in about {further} further {'iteration' if further == 1 else 'iterations'}"
        if energies is None:  # an estimate with no energy decline: its energy test was met
            words += (
                f"; at that rate it would reach its stop tolerance ({stop} m³/s) {about}, an "
                "estimate for the flow change alone (the continuity and energy residuals must "
                "also meet their tolerances)"
            )
        elif flow_out:
            words += (
                f"; at those rates its flow change would be within its stop tolerance "
                f"({stop} m³/s) and its energy residual within its tolerance ({etol} m) "
                f"{about}, an estimate for those two alone ({others})"
            )
        else:
            words += (
                f"; at that rate its energy residual would reach its tolerance ({etol} m) "
                f"{about}, an estimate for the energy residual alone ({others})"
            )
    if decline.limit >= largest:
        advice = f"Maximum iterations is already the largest allowed ({largest})"
    elif further is not None and decline.limit + further > largest:
        past = "though the estimate goes past it"
        advice = (
            f"raising Maximum iterations to its largest ({largest}) may let it converge "
            f"({past}){after}"
            if after
            else f"raising Maximum iterations to its largest ({largest}) may let it converge, "
            f"{past}"
        )
    else:
        advice = f"raising Maximum iterations (at most {largest}) may let it converge{after}"
    return f"{words}; " + ", and ".join(part for part in (back, advice) if part)


def _window(first: float, last: float, tolerance: float, *, apart: bool) -> tuple[str, str, str]:
    """A falling window's first and last values and the last's tolerance as the words print them
    (``_converging_words``; proposal solver-limits.md §3 D6a): all three at one number of
    significant digits, the fewest from three at which the first prints apart from the last, the
    last as ``_apart`` would have it (not four figures ending in a 5, ``_past_a_five``) and, where
    ``apart`` (words that say the last would reach its tolerance), apart from its tolerance.
    Rounding is monotone and the first is above the last, so at that number of digits the first
    prints above the last, the last above its tolerance where ``apart`` (the last above it) and at
    or below it where the flow change is within its stop (the last at or below it). Printed each
    on its own (the first at three digits beside the last as ``_apart`` printed it), a window that
    fell by less than one three-digit step read as a rise, 'from 1.23e-05 m³/s to 1.23478e-05
    m³/s' (first 1.23490e-05, last 1.23478e-05, stop 1.23477e-05: the design of D6), or as no
    fall; and a print of the first chosen alone to lie above the last's print is not enough,
    where the last's print rounds up past the first (1.2251e-05 reads 1.23e-05 at three beside a
    first of 1.2252e-05, and 1.23416e-05 reads 1.2342e-05 apart from a stop of 1.2341e-05: the
    review of D6). Ten iterations falling by less than one three-digit step (under 1 % in all) are
    a slow, steady decline, each ratio above about 0.999, which ``gga.steady_decline`` lets pass
    (STEADY_DECLINE_SLOW), and near the root before it (ratios of 0.9999 hold there too).
    Where no print of 15 digits or fewer qualifies, the first prints as its ``repr``, the last as
    ``_exact_enough``'s and the tolerance as its ``repr`` (``_apart``), or as the last where it is
    the same double (a flow change at its stop tolerance): each reads back as its own double, and
    reading back is monotone too, so the order holds."""
    for digits in range(3, 16):
        shown = (f"{first:.{digits}g}", f"{last:.{digits}g}", f"{tolerance:.{digits}g}")
        if (
            shown[0] != shown[1]
            and not _past_a_five(shown[1])
            and not (apart and shown[1] == shown[2])
        ):
            return shown
    last_shown = _exact_enough(last)
    return repr(first), last_shown, last_shown if tolerance == last else repr(tolerance)


def _apart(value: float, tolerance: float) -> tuple[str, str]:
    """A last value above its tolerance, and that tolerance, as the words print them: to three
    significant digits, or to the fewest more that print the two apart, passing over the prints
    of the value described below, so that words saying the value would reach its tolerance never
    print it equal to that tolerance, which the stop test (``≤``) would read as within it already
    (an energy residual of 1.0014e-7 m against a tolerance of 1e-7 m reads 1e-07 at three: a
    0.3048 m spool of CS-3 at Tolerance 1e-3 and Maximum iterations 256; round 5's review of CS-3,
    B1). Rounding is monotone, so the value prints above its tolerance. A print of the value whose
    figures, trailing zeros aside, are four ending in a 5 is passed over (``_past_a_five``):
    3.315e-11 m³/s reads 3.32e-11 rounded to three, where the message's first part prints the same
    value as 3.31e-11 (the last flow change of a 0.3146 m spool at Tolerance 1e-9 and Maximum
    iterations 325, 3.3147e-11 m³/s; round 6's review of CS-3, N1), and 12250 is such a print
    (round 7's review, R1). Any other print of it rounds, half up and half even alike, to its
    three-digit print: a rounding boundary between the value and its print would be a nearer
    print. Where no print of 15 digits or fewer qualifies, the tolerance is the shortest string
    that reads back as it (``repr``), and the value too, unless that is itself four figures ending
    in a 5 where the value is the double nearest such a print, not the print exactly (the double
    nearest 1.015e-14; none in any recorded solve; round 7's review, R2): it then takes more
    figures of its exact value (``_exact_enough``; proposal solver-limits.md §3 D6b), and only an
    exact tie (0.3125) keeps such a ``repr``. The ``repr`` of distinct doubles reads back as
    distinct doubles, and so do distinct prints of 15 digits or fewer of normal doubles (above
    2.2e-308; the stop tolerances are 1e-14 or more): in the subnormals 1e-321 and 9.98e-322 read
    back as one double (round 8's review, N10), and at 16 digits 1e-11 and the double above it
    print apart and read back alike (round 6's review, N2). The words print a window's last value
    beside its first too (``_window``); this is that print with no first value to tell apart, a
    first above every print."""
    _, shown, beside = _window(math.inf, value, tolerance, apart=True)
    return shown, beside


def _past_a_five(shown: str) -> bool:
    """Whether a print's figures, trailing zeros aside, are four ending in a 5 (``_apart``): the
    print of a three-digit rounding boundary, which rounds half up and half even apart."""
    figures = "".join(map(str, Decimal(shown).as_tuple().digits)).rstrip("0")
    return len(figures) == 4 and figures[3] == "5"


def _exact_enough(value: float) -> str:
    """The shortest string that reads back as ``value`` (``repr``), or, where that is four figures
    ending in a 5 (``_past_a_five``) and the value is not that decimal exactly, the fewest more
    figures of the value's exact decimal expansion that show its side of that tie (proposal
    solver-limits.md §3 D6b): the double nearest 1.015e-14, 1.01499999999999996…e-14 exactly,
    prints 1.01499999999999997e-14 (its ``repr``, 1.015e-14, rounds half up to 1.02e-14 beside
    the 1.01e-14 of the message's first part). Rounded to those figures, the value lands on its
    own side of the tie, no farther from it than the tie (a print that rounds it away from the tie
    is within half a unit of its last figure, and the tie, at least that far, is on the other
    side), so it reads back as the same double, as the tie does. An exact tie (0.3125, a dyadic
    decimal) has no other side and keeps its ``repr``. The print is written as ``repr`` writes
    a float: in plain decimals from 1e-4 to below 1e16, else with an exponent of at least two
    digits."""
    shown = repr(value)
    exact = Decimal(value)
    if not _past_a_five(shown) or exact == Decimal(shown):
        return shown
    for digits in range(5, len(exact.as_tuple().digits) + 1):
        rounded = Decimal(f"{exact:.{digits - 1}e}")
        if not _past_a_five(str(rounded)):
            if -4 <= rounded.adjusted() < 16:
                return f"{rounded:f}"
            mantissa, _, power = f"{rounded:e}".partition("e")
            return f"{mantissa}e{int(power):+03d}"
    return shown  # not reached: the value's own figures are not the tie's


def _largest_ratio(window: Sequence[float]) -> Fraction:
    """The largest ratio of a value of a falling window to the one before, in exact arithmetic:
    the float quotient ``b / a`` can round below it (0.0005560253060459474 / 0.0007413670747279298
    is 0.75 as a double, 3.7e-17 below the exact quotient; round 4's review of CS-3, W3)."""
    return max(Fraction(b) / Fraction(a) for a, b in itertools.pairwise(window))


def _below_one(ratio: float | Fraction) -> str:
    """A ratio below 1 as a bound that is true of it: rounded up to three significant digits, or
    to as many more as keep it below 1 (0.9996 would read 1 at three), from its exact value
    (a float's exact binary value, or a ``Fraction``), so that "each time to R or less" holds:
    R ≥ ratio and R < 1. Its ratio is a falling window's largest quotient (``_largest_ratio``),
    above 0 and below 1; at 1 or more no bound below 1 exists and it would not return (round 6's
    review of CS-3, N4)."""
    exact = Fraction(ratio)
    if exact <= 0:  # no window's ratio: each value of a falling window is above 0 (``_falling``)
        return "0"
    lead = -1
    while exact < Fraction(10) ** lead:
        lead -= 1  # 10^lead ≤ exact < 10^(lead + 1)
    digits = 3
    while True:
        places = digits - 1 - lead  # the decimal places of the last digit kept
        bound = math.ceil(exact * 10**places)
        if bound < 10**places:
            return f"{Decimal(bound).scaleb(-places).normalize():f}"
        digits += 1


def _active_controls(controls: dict[str, Control], members: list[str]) -> str:
    """How a non-convergence message names the active elements its fallbacks changed: 'control
    valves' as ever, 'controls' once a speed-controlled pump is among them."""
    if any(controls[cid].kind == "pump" for cid in members if cid in controls):
        return "controls"
    return "control valves"


def _over_controlled(
    built: BuiltNetwork,
    result: GgaResult,
    controls: dict[str, Control],
    states: list[LinkState],
) -> tuple[str, list[str]] | None:
    """(message, ids) when a converged state holds a speed-controlled pump in series with
    another flow control at the same flow, else None (CLAUDE.md D11).

    A speed-controlled pump at a speed limit, or an open FCV, whose solved flow equals its
    setpoint (to within Qtol, or the inner solve's flow resolution where that is coarser) sits
    on the edge of regulating: its rule (``flow_pump_status`` X1/N1, ``fcv_status``) compares
    the flow with the setpoint exactly, so rounding decides whether it stays at the limit. When
    another active flow control fixes that same flow (two flow pumps, or a flow pump and an
    FCV, in series with equal setpoints), the state is not unique: any split of the head
    between them holds both setpoints, and the pressure between them is undetermined (AFT
    Fathom: no solution; PIPE-FLO: over controlled). Such a state is reported as not
    converged, naming them, whichever side the rounding fell on. The test: with that element
    holding its setpoint too, the inner solve finds the pressure between it and another
    active flow control undetermined (``GgaResult.undetermined_links``). Only states with a
    speed-controlled pump among those named are concerned, so networks without speed control
    keep their v1 results; a pump whose control a system-curve solve replaces by a forced flow,
    or that is off, regulates nothing (``Control.fixed``).

    An assigned-flow node fixes a flow too (TSD §4.8): a flow control at its limit that alone
    feeds assigned-flow nodes taking its setpoint flow (the inner solve names them,
    ``GgaResult.undetermined_nodes``, with flows that balance to within that tolerance) is
    over-controlled the same way, whether or not it is a pump; only networks with assigned flows
    are concerned. The ids returned are the controls': the nodes, which have no status, are named
    in the message only (``ConvergenceReport.oscillating_components``)."""
    pumps = {
        control.link
        for cid, control in controls.items()
        if control.kind == "pump" and not control.fixed and built.pumps[cid].control is not None
    }
    assigned = any(node.demand != 0.0 for node in built.network.nodes)
    if not pumps and not assigned:
        return None
    flows = result.flows
    q_scale = float(np.max(np.abs(flows), initial=0.0))
    tol = max(QTOL, CONTINUITY_RTOL * q_scale + CONTINUITY_ATOL)
    for cid, control in sorted(controls.items()):
        if control.fixed:
            continue
        setpoint: float | None = None
        if control.kind == "pump" and control.status in (Status.OPEN, Status.MIN_SPEED):
            pump_control = built.pumps[cid].control
            setpoint = pump_control.setpoint if pump_control is not None else None
        elif control.kind == "fcv" and control.status is Status.OPEN:
            valve = built.valves[cid].component
            assert isinstance(valve, ControlValve)
            setpoint = valve.setpoint
        if setpoint is None or abs(float(flows[control.link]) - setpoint) > tol:
            continue
        trial = list(states)
        trial[control.link] = LinkState(LinkMode.FIXED_FLOW, setpoint)
        check = solve_gga(built.network, trial, tolerance=1.0, max_iterations=0)
        named = check.undetermined_links
        if control.link in named and check.undetermined_nodes:
            if abs(check.undetermined_imbalance) <= tol:
                ids, nodes = _assigned_ids(built, check)
                return (
                    f"the control(s) {_quoted(ids)} and assigned-flow node(s) "
                    f"{_quoted(nodes)} fix the same flow with no reservoir or reference node "
                    f"fixing the pressure between them, and '{cid}' carries exactly its "
                    "setpoint flow at its limit, so it could hold its setpoint: its throttling "
                    "or speed and that pressure are undetermined (over-controlled)",
                    ids,
                )
        elif control.link in named and any(k in pumps for k in named):
            ids = sorted({built.network.links[k].key for k in named})
            return (
                f"the controls {', '.join(ids)} are in series with no reservoir or reference "
                f"node fixing the pressure between them, and '{cid}' carries exactly its "
                "setpoint flow at its limit, so each could hold its setpoint: their speeds or "
                "throttling and that pressure are undetermined (over-controlled, e.g. equal "
                "flow setpoints in series)",
                ids,
            )
    return None


def _equal_setpoints_note(
    built: BuiltNetwork,
    controls: dict[str, Control],
    states: list[LinkState],
    members: list[str],
) -> str:
    """For a solve that ends not converged, the reason when the elements whose statuses cycle
    include flow controls in series with equal setpoints (two speed-controlled pumps, or one
    and an FCV), else ''. Their statuses cycle because the pressure between them is
    undetermined (proposal §4.6): held at their setpoints together, the inner solve finds that
    pressure undetermined (``GgaResult.undetermined_links``), the test ``_over_controlled``
    makes for a converged state. Only cycles with a speed-controlled pump among the named
    controls are concerned, so valve-only messages keep their v1 words."""
    pumps = {
        control.link
        for cid, control in controls.items()
        if control.kind == "pump" and not control.fixed and built.pumps[cid].control is not None
    }
    setpoints: dict[int, float] = {}
    for cid in members:
        control = controls.get(cid)
        if control is None or control.fixed:
            continue
        if control.link in pumps:
            pump_control = built.pumps[cid].control
            assert pump_control is not None
            setpoints[control.link] = pump_control.setpoint
        elif control.kind == "fcv":
            valve = built.valves[cid].component
            assert isinstance(valve, ControlValve)
            setpoints[control.link] = valve.setpoint
    if len(setpoints) < 2 or not setpoints.keys() & pumps:
        return ""
    trial = list(states)
    for link, setpoint in setpoints.items():
        trial[link] = LinkState(LinkMode.FIXED_FLOW, setpoint)
    check = solve_gga(built.network, trial, tolerance=1.0, max_iterations=0)
    named = sorted(k for k in set(check.undetermined_links) if k in setpoints)
    values = [setpoints[k] for k in named]
    if len(named) < 2 or not any(k in pumps for k in named) or max(values) - min(values) > QTOL:
        return ""
    ids = ", ".join(sorted(built.network.links[k].key for k in named))
    return (
        f"the controls {ids} are in series with equal flow setpoints and no reservoir or "
        "reference node fixing the pressure between them, so each could hold its setpoint: "
        "their speeds or throttling and that pressure are undetermined (over-controlled); "
    )


def _assigned_ids(built: BuiltNetwork, check: GgaResult) -> tuple[list[str], list[str]]:
    """The ids of the controls and the assigned-flow nodes an inner solve names as meeting with
    no fixed head between them (``GgaResult.undetermined_nodes``)."""
    net = built.network
    controls = sorted({net.links[k].key for k in check.undetermined_links})
    nodes = sorted({net.nodes[v].component_id for v in check.undetermined_nodes})
    return controls, nodes


def _quoted(ids: list[str]) -> str:
    return ", ".join(f"'{i}'" for i in ids)


def _assigned_flow_note(
    built: BuiltNetwork, controls: dict[str, Control], states: list[LinkState]
) -> tuple[str, list[str], bool]:
    """For a solve that ends not converged, the reason when a flow control alone feeds
    assigned-flow nodes (TSD §4.8), with the ids of the controls it names (the nodes, which have
    no status, are named in the message only: ``ConvergenceReport.oscillating_components``) and
    whether it is over-controlled, else ('', [], False). Held at its setpoint, the inner solve
    names it and those nodes (``GgaResult.undetermined_nodes``). With flows that balance to
    within Qtol, any throttling or speed holds it, and the pressure between them is
    undetermined, so its status flips between its limit (where the nodes' flow is its setpoint,
    on the edge of its rule) and holding it: over-controlled, a state that is not unique rather
    than missing. When it is the only control named and the nodes' net flow through it is one it
    never passes (reverse flow, or more than an FCV's setpoint), no steady state carries their
    flows in these statuses (a plain inner-solve failure in its open state would otherwise be
    all the message says). Each FCV and speed-controlled pump that the rules govern is tested
    alone; networks without assigned flows are not concerned."""
    net = built.network
    if not any(node.demand != 0.0 for node in net.nodes):
        return "", [], False
    for cid, control in sorted(controls.items()):
        if control.fixed:
            continue
        setpoint: float | None = None
        if control.kind == "pump":
            pump_control = built.pumps[cid].control
            setpoint = pump_control.setpoint if pump_control is not None else None
        elif control.kind == "fcv":
            valve = built.valves[cid].component
            assert isinstance(valve, ControlValve)
            setpoint = valve.setpoint
        if setpoint is None:
            continue
        trial = list(states)
        trial[control.link] = LinkState(LinkMode.FIXED_FLOW, setpoint)
        check = solve_gga(net, trial, tolerance=1.0, max_iterations=0)
        if control.link not in check.undetermined_links or not check.undetermined_nodes:
            continue
        ids, nodes = _assigned_ids(built, check)
        if abs(check.undetermined_imbalance) <= QTOL:
            return (
                f"the control(s) {_quoted(ids)} and assigned-flow node(s) {_quoted(nodes)} "
                "fix the same flow with no reservoir or reference node fixing the pressure "
                "between them, so the control could hold it at any throttling or speed: that "
                "and the pressure are undetermined (over-controlled); ",
                ids,
                True,
            )
        if check.undetermined_links != [control.link]:
            continue
        # The nodes' net flow and the control's fixed flow into their part (imbalance = fixed
        # flow in − net flow out): the flow they need through the control, forward positive.
        total = math.fsum(net.nodes[v].demand for v in check.undetermined_nodes)
        forward = total if check.undetermined_imbalance + total > 0.0 else -total
        if forward < -QTOL:
            amount = f"they would send {-forward:.6g} m³/s back through it"
        elif control.kind == "fcv" and forward > setpoint + QTOL:
            amount = (
                f"they take {forward:.6g} m³/s through it, more than its setpoint "
                f"({setpoint:.6g} m³/s)"
            )
        else:
            continue  # it passes their flow open (an FCV) or at a speed limit (a pump)
        return (
            f"in these statuses only {KIND_NAMES[control.kind]} '{cid}' can connect "
            f"assigned-flow node(s) {_quoted(nodes)} to a reservoir or reference node, and "
            f"{amount} ({RULES[control.kind]}), so no steady state carries their flows; ",
            [cid],
            False,
        )
    return "", [], False


def _over_control_note(
    built: BuiltNetwork,
    controls: dict[str, Control],
    states: list[LinkState],
    members: list[str],
    *,
    equal: bool = True,
) -> tuple[str, list[str]]:
    """The note a not-converged message starts with when flow controls are over-controlled, or
    one alone feeds assigned flows it cannot pass, and the ids the solve names:
    ``_equal_setpoints_note`` (when ``equal``, as before), else ``_assigned_flow_note`` with the
    ids of its controls added to ``members``; ('', members) otherwise."""
    note = _equal_setpoints_note(built, controls, states, members) if equal else ""
    if note:
        return note, members
    extra, ids, _ = _assigned_flow_note(built, controls, states)
    if not ids:
        return "", members
    return extra, sorted({*members, *ids})


def _closed_element(built: BuiltNetwork, control: Control, starved: bool) -> str:
    """How a message names a closed element and why it is closed: the status the user set, a
    side with no fixed head (``GgaResult.starved_links``), or its status rule."""
    cid = control.component_id
    name = f"{KIND_NAMES[control.kind]} '{cid}'"
    if control.fixed:
        status = (
            built.pumps[cid].component.status
            if control.kind == "pump"
            else built.valves[cid].component.status
        )
        return f"{name} ({FIXED_CLOSED.get(status, status)})"
    if starved:
        return f"{name} (closed: a side of it reaches no reservoir or reference node)"
    return f"{name} (closed by its status rule: {RULES[control.kind]})"


def _disconnected_report(
    built: BuiltNetwork, result: GgaResult, controls: dict[str, Control], states: list[LinkState]
) -> str:
    """Why a solve whose rules leave a disconnected section (``GgaResult.
    disconnected_sections``) has no steady state: its assigned-flow nodes, and the elements
    closed around it (``disconnected_openings`` re-opens none of them)."""
    net = built.network
    cut_off = {v for nodes in result.disconnected_sections for v in nodes}
    starved = set(result.starved_links)
    by_link = {c.link: c for c in controls.values()}
    around: list[str] = []
    for link, state in zip(net.links, states, strict=True):
        if (link.start in cut_off) == (link.end in cut_off):
            continue
        if link.index in built.held_closed:
            continue  # inside a pump station whose rest is solved: no element's to re-open
        if state.mode is not LinkMode.CLOSED and link.index not in starved:
            continue
        control = by_link.get(link.index)
        if control is not None:
            around.append(_closed_element(built, control, link.index in starved))
        elif link.port_id is not None and link.component_id is not None:
            branch = built.branches[link.component_id].branch_type
            around.append(
                f"{branch} '{link.component_id}' (its {link.port_id} leg held at zero flow)"
            )
    closed = f"; closed around it: {', '.join(sorted(around))}" if around else ""
    return disconnected_message(net, result.disconnected_sections) + closed


def _unsupported(
    out: OuterLoopResult, branches: dict[str, BranchTracker], unsupported: list[str]
) -> OuterLoopResult:
    for bid in unsupported:
        b = branches[bid]
        out.flags.append(
            make_flag(
                "UNSUPPORTED_FLOW_PATTERN",
                "invalid",
                f"wye '{bid}': the solved flow pattern ({b.solution.pattern}) has its combined "
                "flow through the angled leg, which no cited correlation covers; use lossModel "
                "'ideal' for this wye or a tee",
                component_id=bid,
            )
        )
    out.message = (
        f"unsupported branch flow pattern at {', '.join(unsupported)}: no cited loss "
        "correlation (design §5.4)"
    )
    return out
