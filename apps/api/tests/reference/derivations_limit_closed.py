"""Closed forms for system-curve limit points of slice B-closed (docs/proposals/solver-limits.md
§6.3, B2-1; CLAUDE.md D4, D6, D9, D10): a point at the flow limit where the status rules close
the cut from every start, so the point's own solve converges from none, and still a ray of
heads holds there ('lower' from a foot an element in the freed part sets), every head holds
('both', at a limit with no floor and at a floor equal to the limit), or only a segment holds
(no vertical may be claimed: the point keeps ``not_converged``).

Written from the proposal (§6.3 and its §10 records of slices B-engine and B-bounds), D10, D9,
TSD §5.6, the models (``models/api.py``) and the existing reference tests by a tester who did not
read ``services/``; nothing here imports ``opensolve_pipe.services``. The laws are the suite's
own: ``line.Line`` (Darcy–Weisbach, f from ``fluids.friction.Colebrook`` (Colebrook 1939, the
closed-form Lambert-W solution, design §2.1), the fitting K from the ``fluids.fittings``
functions ``line.FITTING_SOURCES`` names); ``element_laws.pump_head`` (the PCHIP curve, design
§2.2); ``element_laws.valve_k`` (a swing check valve's K is
``fluids.fittings.K_swing_check_valve_Crane(D)``, Crane TP-410 2009 via fluids 1.3.1, at its inlet
pipe's bore; an FCV, PRV or PSV without a resistance is ideal, K = 0 fully open);
``element_laws.setpoint_head`` (a control valve's setting head h_set(Q) = z + p_set/(ρg) +
v(Q)²/(2g) at its held port: a PRV's outlet, a PSV's inlet, the setpoint a gauge static pressure,
CLAUDE.md D4); ``element_laws.valve_state_problem`` and ``pump_state_problem`` (the status rules
of design §5 in EGL form: EPANET 2.2 cvstatus, prvstatus, psvstatus and fcvstatus, our FCV
closing on reverse head; CLAUDE.md D9) and ``element_laws.valve_move`` (the same rules as moves
from a status, for an element at zero flow, where more than one status holds). Ideal tees hold one
EGL at their three ports (lossModel 'ideal'). Every pipe, elevation, level, curve point, flow and
setpoint is a test input. g is ``fluids.constants.g`` (``derivations.G``); ρ the project fluid's
density, 998 kg/m³ (``derivations.FLUID_A``, a test input).

The flow limit and its floor are found as slice B-bounds' derivations find them
(``derivations_limit_bounds``, Gale 1957 with Ford and Fulkerson 1956): with the pump replaced by
a forced flow q, suction → discharge, a steady state needs a flow that meets every assigned flow
with each element inside what it can pass (a pipe or ideal tee any flow either way; a check valve,
PRV or PSV any flow forward and nothing back; an FCV at most its setpoint forward and nothing
back); the fixed-head nodes act as one node G; for every set X of nodes holding the discharge but
not the suction the net injection into X is at most the capacity leaving it, so the limit is the
least c⁺(X) − b(X), and the floor the greatest b(X) − c⁺(X) over the sets holding the suction but
not the discharge. A PSV's or PRV's setting is no capacity: these bounds do not see it, and the
derivations below show where it makes a forced flow below the limit impossible.

The heads that hold at a forced flow q are the heads H = EGL(PU:discharge) − EGL(PU:suction) of
the steady states that carry q (CLAUDE.md D10: a point "claims a vertical only where it shows
it"); the published reason description (``SystemCurvePoint.reason``) gives valve_at_switch with
openHeadBound 'lower' (any head at or above openHead), 'upper' (at or below) or 'both' (any).

1. ``PsvFoot``: a PSV in the freed part sets the foot ('lower')
----------------------------------------------------------------

The network (the shape of the proposal's network G2b, §6.3: "report 'lower' (G2b …)"; here
with inputs of its own)::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T1:run_inlet                  T1 an ideal tee
    T1:run_outlet → L3 → VP (PSV, p_VP, ideal) → L4 → D1 (assigned flow, demand d)
    R0 (H_R0) → L5 → V1 (swing check, cracking 0) → L6 → T1:branch

Parts (the one-way elements split them): Z0 (PU's discharge, L2, T1, L3, L6), ZD (L4, D1, behind
VP) and G (R1, L1, PU's suction, R0, L5). Injections: the discharge q, the suction −q, D1 −d, so G
d. The sets holding the discharge and not the suction: Z0 (VP leaves it forward, unlimited: no
bound) and Z0 + ZD (only V1 leaves it, backwards, passing nothing; b = −d): the limit is q_L = d,
the cut {V1}, counting D1, what the cut passes 0. The sets holding the suction and not the
discharge: G and G + ZD, each left by V1 forward, unlimited: no floor.

The PSV's setting (``PsvFoot.setting_head``): VP passing Q with its inlet port at elevation z_VP
holds h_set,VP(Q) = z_VP + p_VP/(ρg) + v_L3(Q)²/(2g) at its inlet (``setpoint_head``). By
psvstatus a PSV passing flow is open with its inlet at or above h_set (open → active once
h_in < h_set − Htol) or active with its inlet held at h_set (its outlet below it); closed it
passes nothing. So VP passes D1's d only with EGL(VP:inlet) ≥ h_set,VP(d) (to Htol), that is

    EGL(T1) ≥ E_low = h_set,VP(d) + h_L3(d)                         (``PsvFoot.low_egl``)

(L3 carries d: VP is D1's only feed and passes nothing back). The inputs put E_low above H_R0 by
more than STATE_MARGIN (asserted, ``PsvFoot.check_inputs``).

- q < d: continuity at T1 needs V1 to pass d − q > 0 into T1, so V1 is open with a forward head:
  EGL(T1) = H_R0 − [h_L5 + h_V1 + h_L6](d − q) < H_R0 < E_low, and VP cannot pass d. No steady
  state carries q: the grid's points below d have no head (the bounds above do not see the PSV's
  setting, so they are not below_floor: their reason says the solve found no steady state or did
  not converge).
- q = d (the limit): V1 passes nothing (continuity), so EGL(T1) ≥ H_R0 by its rule (open at zero
  flow at H_R0, or closed above it); and EGL(T1) ≥ E_low > H_R0, so V1 is closed by more than
  STATE_MARGIN in every state that holds: the cut is closed in every one, and then nothing fixes
  the pressure of Z0 + ZD (D1 an assigned flow, never a fixed head, SDD §4.11; PU the forced flow;
  VP active would hold its inlet, but its outlet's part, L4 and D1, would then have nothing fixing
  it). Every EGL(T1) ≥ E_low holds (VP open above E_low, active or open at it), and none below:
  the heads across PU that hold are the ray

      H ≥ H_foot = h_set,VP(d) + h_L3(d) + h_L2(d) + h_L1(d) − H_R1         (``open_head``)

  the head across the pump at which VP, the element that closes below it, reaches its switch
  (its inlet at its setting). That is valve_at_switch with openHead H_foot and openHeadBound
  'lower', naming the cut (V1, the element the beyond_limit points name; proposal §6.3 and its
  prototype's report: "G2b names V1, not VP: the claim is the closed cut's ray; VP is what sets
  the foot").
- q > d: the excess q − d would have to leave through V1 backwards: beyond_limit, V1 and D1
  named, limitFlow d, passedFlow 0 (the 1.6.2 rule, unchanged).

The case's own solve (``PsvFoot.duty``): PU on ``curve_a`` at d gives H_a(d), above H_foot by
far, so VP is open and V1 closed and PU runs at (d, H_a(d)) on the vertical: every steady state
of the real network has PU passing d (continuity at T1 as above: a forward flow through V1 would
close VP), with the head its curve gives there.

The pins (``pin_curve``: PU on a straight curve through (d, H_t) falling PIN_DROP over half of
d, four collinear points, so PCHIP's law is that line, as ``derivations_limit_verticals``'
pins with a smaller drop, so that heads down to PIN_DROP can be pinned; in these networks every
steady state of the real network has PU at the limit's flow, so the curve needs no steepness to
leave no crossing below it): every steady state has PU at d, so

- H_t ≥ H_foot + STATE_MARGIN: the one steady state is PU at (d, H_t), VP open, V1 closed
  (``PsvFoot.held_problem`` asserts both rules there);
- H_t < H_foot: no steady state at any flow, so the solve cannot converge.

2. ``AnyHeadPsv``: a PSV across the cut, below its setting ('both' at a limit alone)
-------------------------------------------------------------------------------------

The network (the shape of the proposal's network E, §6.3: "report … 'both' (E, …)")::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T1:run_inlet                  T1 an ideal tee
    T1:run_outlet → L3 → D1 (assigned flow, demand d)
    R0 (H_R0) → L5 → V1 (PSV, p_V1, ideal) → L6 → T1:branch

Parts: Z0 (PU's discharge, L2, T1, L3, D1, L6) and G (R1, L1, the suction, R0, L5). The limit:
X = Z0, b = −d, V1 passes nothing back: q_L = d, the cut {V1}, counting D1. The floor: X = G, left
by V1 forward, unlimited (the bound does not see its setting): no floor. V1's setting head at its
inlet, h_set,V1(Q) = z_V1 + p_V1/(ρg) + v_L5(Q)²/(2g), lies above H_R0 by more than
STATE_MARGIN at Q = 0 (asserted, ``AnyHeadPsv.check_inputs``).

V1 passes no forward flow at any head: open it needs its inlet at or above h_set,V1, active it
holds its inlet at h_set,V1, and its inlet's EGL is H_R0 − h_L5(q_V1) ≤ H_R0 < h_set,V1(q_V1)
(h_set grows with the flow). So:

- q < d: V1 would have to pass d − q > 0 into T1: no steady state carries q (no head; not
  below_floor, the bounds not seeing the setting).
- q = d: V1 passes nothing, so L5 loses nothing and V1's inlet is at H_R0. At zero flow its
  psvstatus moves (``element_laws.valve_move``) keep it closed at every EGL(T1) = h_out: closed →
  open needs h_out > h_set + Htol and h_in > h_out + Htol, closed → active needs h_in ≥ h_set +
  Htol, and h_in = H_R0 < h_set,V1(0) fails both; open or active at zero flow it would move (open
  → active: h_in < h_set − Htol; active holds its inlet at h_set, which R0 contradicts). So V1 is
  closed at every head, and nothing fixes the pressure of Z0 (D1 an assigned flow, PU the forced
  flow): every head across PU holds, H = EGL(T1) + h_L2(d) + h_L1(d) − H_R1 for any EGL(T1).
  That is valve_at_switch with openHeadBound 'both', naming V1; its openHead is "the head of the
  state that shows any head holding" (the published description), no bound, so the cases assert
  no value for it (foot-independent) beyond its being a head the words quote.
- q > d: beyond_limit (V1, D1, limitFlow d, passedFlow 0).

Pins (``AnyHeadPsv.pin_problem``): with PU on a straight curve through (d, H_t), every steady
state has PU at d (as above), and any H_t holds there, V1 closed: H_t is chosen to put EGL(T1)
below H_R0, between H_R0 and h_set,V1(0), and above h_set,V1(0), each clear of both by more than
STATE_MARGIN.

3. ``AnyHeadFcv0``: an FCV of setpoint 0 across the cut ('both' at a floor equal to the limit)
-----------------------------------------------------------------------------------------------

The network (the shape of the proposal's networks J and J2, §6.3: "B-closed must give 'both' for
J2 in every order and on both kernels")::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T1:run_inlet                  T1 an ideal tee
    T1:run_outlet → L3 → D1 (assigned flow, demand d)
    R0 (H_R0) → L5 → V1 (FCV, setpoint 0, ideal) → L6 → T1:branch

Parts as in 2. The limit: X = Z0, b = −d, V1 passes nothing back: q_L = d. The floor: X = G, b =
d, V1 leaves it forward with capacity 0: q_F = d − 0 = d. The floor equals the limit, both cuts
{V1}, counting D1: below d below_floor, above d beyond_limit, each with limitFlow d and passedFlow
0, and one limit point, at d (the published ``limitPoints`` description: "a floor equal to the
limit … is one point").

At q = d, V1 passes nothing, so its inlet is at H_R0, and every EGL(T1) holds by fcvstatus
(``element_laws.valve_move``, setpoint 0, K = 0 so hml = 0): with a reverse head (EGL(T1) > H_R0)
V1 is closed (closed → open needs a forward head above Htol); with a forward head (EGL(T1) < H_R0)
it is active at zero flow (closed → open on the forward head, open → active once Q ≥ Q_set = 0,
active → open only where H_in − H_out < hml − Htol = −Htol, a reverse head), holding any forward
head; at EGL(T1) = H_R0 open or active at zero flow. Nothing fixes the pressure of Z0 in any of
these but the zero-flow element itself: every head across PU holds at d, from the closed state
(heads above) and from the active one (heads below). That is 'both', naming V1, in every component
order (the proposal: J2's point was `not_converged` in some orders and a head in others to slice
B-bounds, both answers incomplete).

Pins (``AnyHeadFcv0.pin_problem``): PU on a straight curve through (d, H_t), every steady state
having PU at d: H_t chosen to put EGL(T1) below H_R0 (V1 active at zero flow) and above it (V1
closed), each by more than STATE_MARGIN.

4. ``SegmentClosedCut``: a PSV below and a PRV above, the cut closed from every start (no claim)
-------------------------------------------------------------------------------------------------

The network (the closed cut of 1 with a supply entering the freed part through a PRV, the
bounded shape of the proposal's network Q3, §6.1 B2-5)::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T2:run_inlet                  T1, T2 ideal tees
    T2:run_outlet → L9 → T1:run_inlet
    T1:run_outlet → L3 → VP (PSV, p_VP, ideal) → L4 → D1 (assigned flow, demand d)
    R0 (H_R0) → L5 → V1 (swing check, cracking 0) → L6 → T1:branch
    S3 (assigned flow, supply s) → L7 → VR (PRV, p_VR, ideal) → L8 → T2:branch

Parts: Z0 (PU's discharge, L2, T2, L8, L9, T1, L3, L6), ZD (L4, D1), ZS (S3, L7) and G. The sets
holding the discharge and not the suction: Z0 and Z0 + ZS are left by VP forward (unlimited); Z0
+ ZD only by V1 and VR backwards (nothing), b = −d: bound d; Z0 + ZD + ZS only by V1 backwards, b
= s − d: bound d − s. So q_L = d − s, the cut {V1}, counting D1 and S3. The sets holding the
suction: each is left by V1 forward, unlimited: no floor.

At q = q_L, L9 carries q_L + s = d (S3's supply has only VR, which passes nothing back, to leave
by; T2 joins it to PU's flow), VP passes d and VR passes s. VP's inlet at or above its setting, as
in 1: EGL(T1) ≥ h_set,VP(d) + h_L3(d). VR, a PRV passing s, is open with its outlet at or below
its setting h_set,VR(s) = z_VR + p_VR/(ρg) + v_L8(s)²/(2g) at its outlet port (prvstatus: open →
active once h_out ≥ h_set + Htol) or active with its outlet held there: EGL(T2) + h_L8(s) ≤
h_set,VR(s). With EGL(T2) = EGL(T1) + h_L9(d), the heads across PU that hold at q_L are the
segment

    H_low  = h_set,VP(d) + h_L3(d) + h_L9(d) + h_L2(q_L) + h_L1(q_L) − H_R1    (``low_head``)
    H_high = h_set,VR(s) − h_L8(s) + h_L2(q_L) + h_L1(q_L) − H_R1              (``high_head``)

H_low ≤ H ≤ H_high: below H_low VP closes and D1 has no feed; above H_high VR closes and S3 has
no way out. V1 is closed by more than STATE_MARGIN at every one of them (EGL(T1) ≥ h_set,VP(d) +
h_L3(d) > H_R0, asserted), so the cut is closed in every state that holds, and no state fixes the
pressure of the freed part but an active control valve whose own other side then floats (VP
active: L4 and D1; VR active: S3 and L7): from no start can the point's solve converge. The truth
at q_L is a segment, so no vertical is true: 'lower' from H_low would claim every head above
H_high, 'upper' every head below H_low, 'both' every head. The point claims none (CLAUDE.md D10:
"a claim must be shown"; the proposal §6.3: "built only if every claim it makes is certified")
and keeps its `not_converged` (the published description: "A limit point whose solve does not
converge says so").

- q < q_L: V1 would pass q_L − q > 0 into T1, EGL(T1) < H_R0 < h_set,VP(d) + h_L3(d): VP cannot
  pass d, no steady state (no head; not below_floor).
- q > q_L: beyond_limit (V1, D1 and S3, limitFlow q_L, passedFlow 0).

The case's own solve (``SegmentClosedCut.duty``): every steady state of the real network has PU
at q_L (continuity at T1 and T2; a forward flow through V1 would close VP), and PU on ``curve_a``
gives H_a(q_L) inside the segment, more than STATE_MARGIN from each end: PU runs at (q_L,
H_a(q_L)), VP and VR open, V1 closed, the segment's evidence. Pins: H_t inside the segment
holds at (q_L, H_t); above H_high or below H_low no steady state exists, so the solve cannot
converge.

5. ``StationFoot``: network 1 with a two-pump station in PU's place (a group's duty point)
-----------------------------------------------------------------------------------------

The network (the review of the prototype's network station_g2b, BC-R9: "Test station_g2b's duty
point 'lower' at G2b's foot, with its duty check"; CLAUDE.md D21)::

    R1 (H_R1) → L1 → TS:run_inlet                                     TS, TD ideal header tees
    TS:run_outlet → LA1 → PA (curve_a):suction;  PA:discharge → LA2 → TD:run_inlet
    TS:branch → LB1 → PB (curve_a):suction;      PB:discharge → LB2 → TD:branch
    TD:run_outlet → L2 → T1:run_inlet, and T1, VP, D1, R0, V1 as in network 1

The station of PA and PB (pump-groups.md §3.1, by hand from the topology): the smallest part
holding both members' links that meets the rest at exactly two port nodes, a tee centre never
being one, so the header tees lie whole inside: inlet S = TS:run_inlet, outlet D =
TD:run_outlet; interior TS, TD, PA, PB and LA1, LA2, LB1, LB2; arrangement parallel (neither
member's discharge reaches the other's suction inside it). The group system curve (§3.4) closes
the interior and forces the station's flow Q from S to D, so the outside is network 1's with L1
and L2 at the station's ports: its limit is d (the cut {V1}, D1 counted), and at Q = d every rise
EGL(D) − EGL(S) at or above

    H_foot = h_set,VP(d) + h_L3(d) + h_L2(d) + h_L1(d) − H_R1

holds and none below (network 1's derivation word for word, the rise in place of the head):
'lower', V1 named. The case's own solve: every steady state has the station passing d (network
1's continuity); the legs and curves are identical and each member's flow falls as the rise
grows (``curve_a`` falling, PCHIP monotone), so the split is the symmetric one, each member
passing d/2 at the rise

    ΔH_st = H_a(d/2) − h_LA1(d/2) − h_LA2(d/2)                        (``StationFoot.duty``)

(TS and TD ideal, one EGL at their ports), far above H_foot: VP open, V1 closed, both members
running. So the duty's flow is the limit itself: the group system curve's point at the duty's
flow (added to the evenly spaced flows, solved from the case's solve) is the vertical, 'lower'
from H_foot, and no limit point is listed beside it ("neither one of systemPoints' evenly spaced
flows nor the duty's flow"); the system duty check agrees, the duty's rise lying on the
vertical's side (its head null: ``PumpGroupSystemDutyCheck``). The grid's flows below d carry no
steady state, those above are beyond_limit (V1, D1, limitFlow d, passedFlow 0).
"""

import random
from dataclasses import dataclass
from typing import ClassVar

from opensolve_pipe.models.components import CheckValve, Component, ControlValve
from opensolve_pipe.models.piping import PipeConnection
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.pumps import PumpCurve
from tests.reference import derivations as dv
from tests.reference import element_laws as el
from tests.reference.case_format import (
    assigned_flow,
    check_valve,
    control_valve,
    custom_fluid,
    ideal_tee,
    make_project,
    pump,
    pump_curve,
    reservoir,
)
from tests.reference.derivations_limit_bounds import exact_sum
from tests.reference.derivations_limit_verticals import BORE, FLUID_NAME, MU, NU, RHO
from tests.reference.derivations_pumps import curve_a
from tests.reference.line import Line

LISTINGS: tuple[str, ...] = (
    "as listed",
    "reversed",
    *(f"shuffled {seed}" for seed in range(6)),
)
"""The orders of a project's components and connections the cases post: as listed, reversed, and
``random.Random(seed).shuffle`` of each list for seeds 0 to 5 (test inputs). A result must not
depend on the order (proposal §6.1 B2-4; §6.3: "in every order")."""


def _listed(
    listing: str, components: list[Component], connections: list[PipeConnection]
) -> tuple[list[Component], list[PipeConnection]]:
    """The components and connections in ``listing`` (``LISTINGS``)."""
    if listing == "as listed":
        return components, connections
    if listing == "reversed":
        return components[::-1], connections[::-1]
    kind, _, seed = listing.partition(" ")
    if kind != "shuffled" or not seed.isdigit():
        raise ValueError(f"unknown listing {listing!r}")
    shuffle = random.Random(int(seed)).shuffle
    components, connections = list(components), list(connections)
    shuffle(components)
    shuffle(connections)
    return components, connections


def _project(
    pid: str,
    name: str,
    listing: str,
    components: list[Component],
    connections: list[PipeConnection],
    duty: PumpCurve,
) -> Project:
    components, connections = _listed(listing, components, connections)
    return make_project(
        f"{pid}-{listing.replace(' ', '-')}",
        name,
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[duty],
    )


PIN_DROP = 2.5
"""m: a pin curve's fall over half the pinned flow (a test input): b = 2·PIN_DROP/q."""


def pin_curve(flow: float, head: float) -> PumpCurve:
    """A straight pump curve through (flow, head), H(Q) = head + b·(flow − Q), b =
    2·PIN_DROP/flow (test input): four collinear points, so PCHIP's law is the line itself (its
    interior slopes, weighted harmonic means of equal secants, and its three-point end slopes all
    equal the common secant; ``derivations_limit_verticals.pin_curve``, with PIN_DROP here)."""
    return pump_curve(
        "PC-PIN",
        [
            (0.0, head + 2.0 * PIN_DROP),
            (0.5 * flow, head + PIN_DROP),
            (flow, head),
            (1.5 * flow, head - PIN_DROP),
        ],
    )


def pin_head(flow: float, head: float, q: float) -> float:
    """H_PU(Q) of ``pin_curve(flow, head)``: head + b·(flow − Q)."""
    return head + 2.0 * PIN_DROP / flow * (flow - q)


H_R1 = 4.0
"""m: R1's head in every network here (elevation 0, level 4 m; test inputs)."""
H_R0 = 15.0
"""m: R0's head in every network here (elevation 12, level 3 m; test inputs)."""
VALVE_ELEVATION = 1.0
"""m: the elevation of every tee, valve and assigned-flow node here (test input); the valves'
ports take it (no port elevation given)."""

SUCTION = Line(BORE, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
DISCHARGE = Line(BORE, 12.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T1 (T2 in 4)
STANDBY_IN = Line(BORE, 4.0, (("entrance_sharp", 1),))  # L5: R0 → V1:inlet
STANDBY_OUT = Line(BORE, 4.0)  # L6: V1:outlet → T1:branch


def pump_lines(q: float) -> float:
    """h_L1(q) + h_L2(q): the forced flow's own lines, R1 → PU → the first tee."""
    return SUCTION.head_loss(q, NU) + DISCHARGE.head_loss(q, NU)


def head_at(egl: float, q: float) -> float:
    """The head across PU, EGL(first tee) + h_L2(q) + h_L1(q) − H_R1, at PU's flow q."""
    return egl + pump_lines(q) - H_R1


def egl_at(head: float, q: float) -> float:
    """The inverse of ``head_at``: the first tee's EGL with ``head`` across PU at flow q."""
    return head - pump_lines(q) + H_R1


def reservoirs() -> list[Component]:
    return [reservoir("R1", 0.0, 4.0), reservoir("R0", 12.0, 3.0)]


def require_turbulent(*pairs: tuple[float, Line]) -> None:
    """Every (flow, line) given is turbulent (Crane K, design §2.3)."""
    for q, line in pairs:
        dv.require_regime(q, line.d, NU, "turbulent")


# --------------------------------------------------------------------------- 1: PsvFoot

PF_TO_PSV = Line(BORE, 8.0)  # L3: T1:run_outlet → VP:inlet
PF_TO_DEMAND = Line(BORE, 6.0)  # L4: VP:outlet → D1
PF_DEMAND = 0.0174
"""m³/s: D1's demand d (test input), the flow limit; between two flows of the default grid (0 to
1.2 × 0.04 × 1 = 0.048 m³/s, 41 points, steps of 0.0012: 0.0168 and 0.0180)."""
PF_PSV_SETTING = 2.0e5
"""Pa (gauge): VP's setpoint (test input): h_set,VP(0) = 1 + 2·10⁵/(998 g) = 21.44 m."""


@dataclass(frozen=True)
class PsvFoot:
    """Network 1 (module docstring)."""

    d: float = PF_DEMAND
    p_vp: float = PF_PSV_SETTING

    cut_ids: ClassVar[tuple[str, ...]] = ("V1",)
    node_ids: ClassVar[tuple[str, ...]] = ("D1",)

    @property
    def limit(self) -> float:
        """q_L = d (module docstring)."""
        return self.d

    @staticmethod
    def check() -> CheckValve:
        return check_valve("V1", VALVE_ELEVATION, "check")

    def psv(self) -> ControlValve:
        return control_valve("VP", VALVE_ELEVATION, "psv", self.p_vp)

    def project(self, duty_curve: PumpCurve | None = None, listing: str = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default: it sets the default
        range, 0 to 0.048 m³/s), in ``listing``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            *reservoirs(),
            pump("PU", 0.5, duty.id),
            ideal_tee("T1", VALVE_ELEVATION),
            self.psv(),
            assigned_flow("D1", VALVE_ELEVATION, self.d),
            self.check(),
        ]
        connections = [
            SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            PF_TO_PSV.connect("L3", "T1:run_outlet", "VP:inlet"),
            PF_TO_DEMAND.connect("L4", "VP:outlet", "D1:port_1"),
            STANDBY_IN.connect("L5", "R0:port_1", "V1:inlet"),
            STANDBY_OUT.connect("L6", "V1:outlet", "T1:branch"),
        ]
        return _project(
            "ref-psv-foot",
            "A pump feeding a demand through a PSV, beside a check-valved tank below its setting",
            listing,
            components,
            connections,
            duty,
        )

    def setting_head(self, q: float) -> float:
        """h_set,VP(q) = z_VP + p_VP/(ρg) + v_L3(q)²/(2g) at VP's inlet port."""
        z = el.port_elevation(self.psv(), "inlet")
        return el.setpoint_head(z, self.p_vp, RHO, q, PF_TO_PSV.d)

    def low_egl(self) -> float:
        """E_low = h_set,VP(d) + h_L3(d): the least EGL(T1) at which VP passes d."""
        return self.setting_head(self.d) + PF_TO_PSV.head_loss(self.d, NU)

    def open_head(self) -> float:
        """H_foot = h_set,VP(d) + h_L3(d) + h_L2(d) + h_L1(d) − H_R1: VP at its switch."""
        return head_at(self.low_egl(), self.d)

    def check_inputs(self) -> None:
        """Raises unless V1 is closed by its rule with STATE_MARGIN at E_low (so at every
        EGL(T1) that holds at d: the cut is closed in every such state) and every line carrying
        d is turbulent."""
        problem = el.valve_state_problem(
            self.check(), "closed", 0.0, H_R0, self.low_egl(), RHO, el.STATE_MARGIN
        )
        if problem is not None:
            raise ValueError(f"V1 {problem} at E_low {self.low_egl()} m")
        require_turbulent(*((self.d, line) for line in (SUCTION, DISCHARGE, PF_TO_PSV)))
        require_turbulent((self.d, PF_TO_DEMAND))

    def held_problem(self, head: float) -> str | None:
        """None when ``head`` across PU at d holds with VP open (its inlet at least STATE_MARGIN
        above h_set,VP(d)) and V1 closed (by STATE_MARGIN)."""
        egl_t1 = egl_at(head, self.d)
        h_in = egl_t1 - PF_TO_PSV.head_loss(self.d, NU)
        problems = []
        vp = el.valve_state_problem(
            self.psv(), "open", self.d, h_in, h_in, RHO, el.STATE_MARGIN, BORE, BORE
        )
        if vp is not None:
            problems.append(f"VP {vp}")
        v1 = el.valve_state_problem(self.check(), "closed", 0.0, H_R0, egl_t1, RHO, el.STATE_MARGIN)
        if v1 is not None:
            problems.append(f"V1 {v1}")
        return "; ".join(problems) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (d, H_a(d)), VP open and V1 closed
        (``held_problem``), PU running clearly below its shutoff head."""
        head = el.pump_head(curve_a(), 1.0, self.d)
        problem = self.held_problem(head)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", self.d, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return self.d, head


# --------------------------------------------------------------------------- 5: StationFoot

ST_LEG_IN = Line(BORE, 3.0)  # LA1, LB1: TS → a member's suction
ST_LEG_OUT = Line(BORE, 3.0, (("elbow_90_lr", 1),))  # LA2, LB2: a member's discharge → TD


@dataclass(frozen=True)
class StationFoot(PsvFoot):
    """Network 5 (module docstring): network 1 with the station of PA and PB in PU's place."""

    member_ids: ClassVar[tuple[str, ...]] = ("PA", "PB")
    inlet: ClassVar[dict[str, str]] = {"componentId": "TS", "portId": "run_inlet"}
    outlet: ClassVar[dict[str, str]] = {"componentId": "TD", "portId": "run_outlet"}

    def project(self, duty_curve: PumpCurve | None = None, listing: str = "as listed") -> Project:
        """The network with both members on ``duty_curve`` (``curve_a`` by default), in
        ``listing``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            *reservoirs(),
            ideal_tee("TS", 0.5),
            pump("PA", 0.5, duty.id),
            pump("PB", 0.5, duty.id),
            ideal_tee("TD", 0.5),
            ideal_tee("T1", VALVE_ELEVATION),
            self.psv(),
            assigned_flow("D1", VALVE_ELEVATION, self.d),
            self.check(),
        ]
        connections = [
            SUCTION.connect("L1", "R1:port_1", "TS:run_inlet"),
            ST_LEG_IN.connect("LA1", "TS:run_outlet", "PA:suction"),
            ST_LEG_OUT.connect("LA2", "PA:discharge", "TD:run_inlet"),
            ST_LEG_IN.connect("LB1", "TS:branch", "PB:suction"),
            ST_LEG_OUT.connect("LB2", "PB:discharge", "TD:branch"),
            DISCHARGE.connect("L2", "TD:run_outlet", "T1:run_inlet"),
            PF_TO_PSV.connect("L3", "T1:run_outlet", "VP:inlet"),
            PF_TO_DEMAND.connect("L4", "VP:outlet", "D1:port_1"),
            STANDBY_IN.connect("L5", "R0:port_1", "V1:inlet"),
            STANDBY_OUT.connect("L6", "V1:outlet", "T1:branch"),
        ]
        return _project(
            "ref-station-foot",
            "Two pumps in parallel feeding a demand through a PSV, beside a check-valved tank",
            listing,
            components,
            connections,
            duty,
        )

    def duty(self) -> tuple[float, float]:
        """The case's own solve, both members on ``curve_a``: (d, ΔH_st), ΔH_st = H_a(d/2) −
        h_LA1(d/2) − h_LA2(d/2), VP open and V1 closed at that rise (``held_problem``: the
        outside is network 1's, the rise in place of PU's head), each member running clearly
        below its shutoff head with a lift of H_a(d/2), its legs turbulent."""
        half = 0.5 * self.d
        lift = el.pump_head(curve_a(), 1.0, half)
        rise = lift - ST_LEG_IN.head_loss(half, NU) - ST_LEG_OUT.head_loss(half, NU)
        problem = self.held_problem(rise)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", half, lift, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PA, PB {pump_problem}")
        require_turbulent((half, ST_LEG_IN), (half, ST_LEG_OUT))
        return self.d, rise


# --------------------------------------------------------------------------- 2 and 3: any head

AH_DEMAND_LINE = Line(BORE, 10.0)  # L3: T1:run_outlet → D1
AH_PSV_DEMAND = 0.0162
"""m³/s: D1's demand d in network 2 (test input), between the default grid's flows 0.0156 and
0.0168."""
AH_PSV_SETTING = 3.0e5
"""Pa (gauge): V1's setpoint in network 2 (test input): h_set,V1(0) = 1 + 3·10⁵/(998 g) = 31.65 m,
16.65 m above R0's 15 m."""
AH_FCV_DEMAND = 0.0186
"""m³/s: D1's demand d in network 3 (test input), between the default grid's flows 0.0180 and
0.0192."""


@dataclass(frozen=True)
class _AnyHead:
    """Networks 2 and 3: PU feeding D1 through T1, beside a tank R0 behind V1 (module
    docstring)."""

    d: float

    cut_ids: ClassVar[tuple[str, ...]] = ("V1",)
    node_ids: ClassVar[tuple[str, ...]] = ("D1",)
    pid: ClassVar[str] = ""
    title: ClassVar[str] = ""

    @property
    def limit(self) -> float:
        return self.d

    def valve(self) -> ControlValve:
        raise NotImplementedError

    def project(self, duty_curve: PumpCurve | None = None, listing: str = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default), in ``listing``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            *reservoirs(),
            pump("PU", 0.5, duty.id),
            ideal_tee("T1", VALVE_ELEVATION),
            assigned_flow("D1", VALVE_ELEVATION, self.d),
            self.valve(),
        ]
        connections = [
            SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            AH_DEMAND_LINE.connect("L3", "T1:run_outlet", "D1:port_1"),
            STANDBY_IN.connect("L5", "R0:port_1", "V1:inlet"),
            STANDBY_OUT.connect("L6", "V1:outlet", "T1:branch"),
        ]
        return _project(self.pid, self.title, listing, components, connections, duty)

    def pin_heads(self) -> dict[str, float]:
        raise NotImplementedError

    def pin_problem(self, head: float, status: str) -> str | None:
        """None when ``head`` across PU at d holds with V1 at zero flow in ``status``: its rule
        keeps it there (``valve_move`` returns no move, both exactly, tol HTOL, and with every
        inequality that would move it clear by STATE_MARGIN, tol STATE_MARGIN), the state's own
        law holds (closed: nothing passes; active, an FCV: its flow is the setpoint 0 with a
        forward head; a PSV active would hold its inlet at h_set, which R0 contradicts at zero
        flow, so a PSV is held only closed), and every line carrying d is turbulent."""
        require_turbulent((self.d, SUCTION), (self.d, DISCHARGE), (self.d, AH_DEMAND_LINE))
        egl_t1 = egl_at(head, self.d)
        valve = self.valve()
        if status not in ("closed", "active") or (status == "active" and valve.valve_type != "fcv"):
            return f"V1 cannot hold zero flow {status} here"
        if status == "active" and not H_R0 - egl_t1 >= el.STATE_MARGIN:
            return f"V1 active at zero flow needs a forward head (EGL(T1) {egl_t1} m)"
        moves = [
            el.valve_move(valve, status, 0.0, H_R0, egl_t1, RHO, tol, BORE, BORE)
            for tol in (el.HTOL, el.STATE_MARGIN)
        ]
        if moves != [None, None]:
            return f"V1 {status} at EGL(T1) {egl_t1} m moves: {moves}"
        return None


@dataclass(frozen=True)
class AnyHeadPsv(_AnyHead):
    """Network 2 (module docstring)."""

    d: float = AH_PSV_DEMAND
    p_v1: float = AH_PSV_SETTING

    pid: ClassVar[str] = "ref-any-head-psv"
    title: ClassVar[str] = "A pump feeding a demand, beside a tank behind a PSV set above its level"

    def valve(self) -> ControlValve:
        return control_valve("V1", VALVE_ELEVATION, "psv", self.p_v1)

    def setting_head(self, q: float) -> float:
        """h_set,V1(q) = z_V1 + p_V1/(ρg) + v_L5(q)²/(2g) at V1's inlet port."""
        z = el.port_elevation(self.valve(), "inlet")
        return el.setpoint_head(z, self.p_v1, RHO, q, STANDBY_IN.d)

    def check_inputs(self) -> None:
        """Raises unless V1's setting head at zero flow lies STATE_MARGIN above H_R0."""
        if self.setting_head(0.0) - H_R0 < el.STATE_MARGIN:
            raise ValueError(f"h_set,V1(0) {self.setting_head(0.0)} m is not above H_R0")

    def pin_heads(self) -> dict[str, float]:
        """Heads across PU at d that put EGL(T1) 5 m below H_R0, halfway between H_R0 and
        h_set,V1(0), and 20 m above h_set,V1(0) (test inputs)."""
        top = self.setting_head(0.0)
        return {
            "below R0": head_at(H_R0 - 5.0, self.d),
            "between R0 and the setting": head_at(0.5 * (H_R0 + top), self.d),
            "above the setting": head_at(top + 20.0, self.d),
        }


@dataclass(frozen=True)
class AnyHeadFcv0(_AnyHead):
    """Network 3 (module docstring)."""

    d: float = AH_FCV_DEMAND

    pid: ClassVar[str] = "ref-any-head-fcv0"
    title: ClassVar[str] = "A pump feeding a demand, beside a tank behind an FCV of setpoint 0"

    def valve(self) -> ControlValve:
        return control_valve("V1", VALVE_ELEVATION, "fcv", 0.0)

    @property
    def floor(self) -> float:
        """q_F = d − 0 = d (module docstring): equal to the limit."""
        return exact_sum(self.d, -self.valve().setpoint)

    def pin_heads(self) -> dict[str, float]:
        """Heads across PU at d that put EGL(T1) 5 m below H_R0 (V1 active at zero flow) and
        20 m above it (V1 closed) (test inputs)."""
        return {
            "below R0": head_at(H_R0 - 5.0, self.d),
            "above R0": head_at(H_R0 + 20.0, self.d),
        }


# --------------------------------------------------------------------------- 4: SegmentClosedCut

SC_JOIN = Line(BORE, 4.0)  # L9: T2:run_outlet → T1:run_inlet
SC_TO_PSV = Line(BORE, 8.0)  # L3: T1:run_outlet → VP:inlet
SC_TO_DEMAND = Line(BORE, 6.0)  # L4: VP:outlet → D1
SC_SUPPLY_IN = Line(BORE, 5.0)  # L7: S3 → VR:inlet
SC_SUPPLY_OUT = Line(BORE, 5.0)  # L8: VR:outlet → T2:branch
SC_DEMAND = 0.027
"""m³/s: D1's demand d (test input)."""
SC_SUPPLY = 0.0072
"""m³/s: S3's supply s (test input); q_L = d − s = 0.0198 m³/s lies between the default grid's
flows 0.0192 and 0.0204."""
SC_PSV_SETTING = 2.0e5
"""Pa (gauge): VP's setpoint (test input), h_set,VP(0) = 21.44 m at its inlet."""
SC_PRV_SETTING = 5.0e5
"""Pa (gauge): VR's setpoint (test input), h_set,VR(0) = 1 + 5·10⁵/(998 g) = 52.09 m at its
outlet."""


@dataclass(frozen=True)
class SegmentClosedCut:
    """Network 4 (module docstring)."""

    d: float = SC_DEMAND
    s: float = SC_SUPPLY
    p_vp: float = SC_PSV_SETTING
    p_vr: float = SC_PRV_SETTING

    cut_ids: ClassVar[tuple[str, ...]] = ("V1",)
    node_ids: ClassVar[tuple[str, ...]] = ("D1", "S3")

    @property
    def limit(self) -> float:
        """q_L = d − s, exactly (module docstring)."""
        return exact_sum(self.d, -self.s)

    @staticmethod
    def check() -> CheckValve:
        return check_valve("V1", VALVE_ELEVATION, "check")

    def psv(self) -> ControlValve:
        return control_valve("VP", VALVE_ELEVATION, "psv", self.p_vp)

    def prv(self) -> ControlValve:
        return control_valve("VR", VALVE_ELEVATION, "prv", self.p_vr)

    def project(self, duty_curve: PumpCurve | None = None, listing: str = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default), in ``listing``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            *reservoirs(),
            pump("PU", 0.5, duty.id),
            ideal_tee("T2", VALVE_ELEVATION),
            ideal_tee("T1", VALVE_ELEVATION),
            self.psv(),
            assigned_flow("D1", VALVE_ELEVATION, self.d),
            self.check(),
            assigned_flow("S3", VALVE_ELEVATION, -self.s),
            self.prv(),
        ]
        connections = [
            SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            DISCHARGE.connect("L2", "PU:discharge", "T2:run_inlet"),
            SC_JOIN.connect("L9", "T2:run_outlet", "T1:run_inlet"),
            SC_TO_PSV.connect("L3", "T1:run_outlet", "VP:inlet"),
            SC_TO_DEMAND.connect("L4", "VP:outlet", "D1:port_1"),
            STANDBY_IN.connect("L5", "R0:port_1", "V1:inlet"),
            STANDBY_OUT.connect("L6", "V1:outlet", "T1:branch"),
            SC_SUPPLY_IN.connect("L7", "S3:port_1", "VR:inlet"),
            SC_SUPPLY_OUT.connect("L8", "VR:outlet", "T2:branch"),
        ]
        return _project(
            "ref-segment-closed-cut",
            "A pump and a supply through a PRV feeding a demand through a PSV, beside a check",
            listing,
            components,
            connections,
            duty,
        )

    def psv_setting(self) -> float:
        """h_set,VP(d) = z_VP + p_VP/(ρg) + v_L3(d)²/(2g) at VP's inlet port."""
        z = el.port_elevation(self.psv(), "inlet")
        return el.setpoint_head(z, self.p_vp, RHO, self.d, SC_TO_PSV.d)

    def prv_setting(self) -> float:
        """h_set,VR(s) = z_VR + p_VR/(ρg) + v_L8(s)²/(2g) at VR's outlet port."""
        z = el.port_elevation(self.prv(), "outlet")
        return el.setpoint_head(z, self.p_vr, RHO, self.s, SC_SUPPLY_OUT.d)

    def t2_from_t1(self) -> float:
        """h_L9(d): T2 lies this far above T1 (L9 carries q_L + s = d)."""
        return SC_JOIN.head_loss(self.d, NU)

    def low_head(self) -> float:
        """H_low = h_set,VP(d) + h_L3(d) + h_L9(d) + h_L2(q_L) + h_L1(q_L) − H_R1: VP at its
        switch."""
        egl_t1 = self.psv_setting() + SC_TO_PSV.head_loss(self.d, NU)
        return head_at(egl_t1 + self.t2_from_t1(), self.limit)

    def high_head(self) -> float:
        """H_high = h_set,VR(s) − h_L8(s) + h_L2(q_L) + h_L1(q_L) − H_R1: VR at its switch."""
        egl_t2 = self.prv_setting() - SC_SUPPLY_OUT.head_loss(self.s, NU)
        return head_at(egl_t2, self.limit)

    def check_inputs(self) -> None:
        """Raises unless the segment is real (H_high more than 1 m above H_low), V1 is closed
        with STATE_MARGIN at its foot (so at every head of it) and every line carrying flow at
        q_L is turbulent."""
        if self.high_head() - self.low_head() < 1.0:
            raise ValueError("the segment is not real")
        egl_t1 = self.psv_setting() + SC_TO_PSV.head_loss(self.d, NU)
        problem = el.valve_state_problem(
            self.check(), "closed", 0.0, H_R0, egl_t1, RHO, el.STATE_MARGIN
        )
        if problem is not None:
            raise ValueError(f"V1 {problem}")
        require_turbulent(
            (self.limit, SUCTION),
            (self.limit, DISCHARGE),
            (self.d, SC_JOIN),
            (self.d, SC_TO_PSV),
            (self.d, SC_TO_DEMAND),
            (self.s, SC_SUPPLY_IN),
            (self.s, SC_SUPPLY_OUT),
        )

    def held_problem(self, head: float) -> str | None:
        """None when ``head`` across PU at q_L holds with VP and VR open and V1 closed, each by
        its rule with STATE_MARGIN: a head inside the segment, clear of both ends."""
        egl_t2 = egl_at(head, self.limit)
        egl_t1 = egl_t2 - self.t2_from_t1()
        vp_in = egl_t1 - SC_TO_PSV.head_loss(self.d, NU)
        vr_out = egl_t2 + SC_SUPPLY_OUT.head_loss(self.s, NU)
        found = {
            "VP": el.valve_state_problem(
                self.psv(), "open", self.d, vp_in, vp_in, RHO, el.STATE_MARGIN, BORE, BORE
            ),
            "VR": el.valve_state_problem(
                self.prv(), "open", self.s, vr_out, vr_out, RHO, el.STATE_MARGIN, BORE, BORE
            ),
            "V1": el.valve_state_problem(
                self.check(), "closed", 0.0, H_R0, egl_t1, RHO, el.STATE_MARGIN
            ),
        }
        named = [f"{cid} {problem}" for cid, problem in found.items() if problem]
        return "; ".join(named) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (q_L, H_a(q_L)), inside the segment
        (``held_problem``), PU running clearly below its shutoff head."""
        head = el.pump_head(curve_a(), 1.0, self.limit)
        problem = self.held_problem(head)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", self.limit, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return self.limit, head
