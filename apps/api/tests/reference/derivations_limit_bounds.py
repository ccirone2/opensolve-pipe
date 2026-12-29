"""Closed forms for three system-curve limit points of slice B-bounds
(docs/proposals/solver-limits.md §6.2: B1-1's least cut, B1-3's floor mirror, B1-4's refusal;
CLAUDE.md D4, D6, D9, D10): a flow limit that is the network's maximum flow where neither of
the two cuts beside the pump is the least, a vertical at a floor whose cut passes nothing with
every head at or below its top holding ('upper'), and a point where the floor equals the limit
but a PRV bounds the heads below, so not every head holds and the point keeps its head.

Written from the proposal, D10, D9, TSD §5.6, the models (``models/api.py``) and the existing
reference tests by a tester who did not read ``services/``; nothing here imports
``opensolve_pipe.services``. The laws are the suite's own: ``line.Line`` (Darcy–Weisbach, f from
``fluids.friction.Colebrook`` (Colebrook 1939, the closed-form Lambert-W solution, design §2.1),
the fitting K from the ``fluids.fittings`` functions ``line.FITTING_SOURCES`` names);
``element_laws.pump_head`` (the PCHIP curve, design §2.2); ``element_laws.valve_k`` (a swing check
valve's K is ``fluids.fittings.K_swing_check_valve_Crane(D)``, Crane TP-410 2009 via fluids 1.3.1,
at its inlet pipe's bore; an FCV or PRV without a resistance is ideal, K = 0 fully open);
``element_laws.setpoint_head`` (a PRV's setting h_set(Q) = z + p_set/(ρg) + v(Q)²/(2g) at its
outlet port, CLAUDE.md D4); ``element_laws.valve_state_problem`` and ``pump_state_problem`` (the
status rules of design §5, EPANET 2.2 cvstatus, fcvstatus and prvstatus in EGL form, our FCV
closing on reverse head and passing no reverse flow, CLAUDE.md D9). Ideal tees hold one EGL at
their three ports. Every pipe, elevation, level, curve point, flow and setpoint is a test input.

The flow limit and the floor (D10, the published ``limitPoints`` description): with the pump
replaced by a forced flow q, suction → discharge, a steady state needs a flow on the network that
meets every assigned flow, the forced flow and the reservoirs' balance, with each element inside
what it can pass (a pipe or ideal tee any flow either way; an FCV at most its setpoint inlet →
outlet and nothing back; a check valve or PRV any flow forward and nothing back). All the fixed-
head nodes exchange any flow among themselves, so they act as one node G whose injection is the
balance of the rest. By Gale's feasibility theorem (Gale 1957, "A theorem on flows in networks",
Pacific J. Math. 7, 1073–1082; with Ford and Fulkerson's max-flow min-cut theorem, 1956) such a
flow exists if and only if, for every set X of nodes, the net injection into X is at most the
capacity of the arcs leaving X. For X holding the discharge but not the suction that reads
q + b(X) ≤ c⁺(X), where b(X) is the injection of X's assigned flows (and of G when X holds it);
so the flow limit is q_L = min over such X of c⁺(X) − b(X), and, from the sets holding the suction
but not the discharge, the floor is q_F = max of b(X) − c⁺(X). A set that cuts a pipe has an arc
of unlimited capacity leaving it, so only unions of the parts the valves separate count, and each
network below has only a few. These are written out per network, with every candidate.

B1-1: the least cut lies inside the network (``LeastCut``)
---------------------------------------------------------

The network (the proposal's "FCVs on parallel paths", crossed, feeding an assigned demand)::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T0:run_inlet                 T0, T1, TB ideal tees
    S1 (assigned flow, supply s) → L3 → T0:branch
    T0:run_outlet → L4 → T1:run_inlet                                  (carries q + s)
    T1:branch → L5 → A1 (FCV a1) → L6 → A2 (FCV a2) → L7 → RA (H_R2)       path A
    T1:run_outlet → L8 → B1 (FCV b1) → L9 → TB:run_inlet                   path B
    TB:branch → L10 → DB (assigned flow, demand d)
    TB:run_outlet → L11 → B2 (FCV b2) → L12 → RB (H_R2)

Every FCV is ideal (K = 0 open). The valves split the network into four parts joined by pipes:
Z0 (the discharge, L2, T0, L3, S1, L4, T1, L5, L8: everything the discharge reaches without
crossing a valve), NA (L6, between A1 and A2), NB (L9, TB, L10, DB, L11, between B1 and B2) and
the reservoirs' part (L7, RA, L12, RB, R1, L1 and the suction, all one with G). The injections:
the discharge q, the suction −q, S1 +s, DB −d, so G's is d − s. The sets holding the discharge
and not the suction (nor G, which the suction reaches through L1 either way; + joins parts):

    X = Z0              arcs leaving: A1 (a1), B1 (b1)     b(X) = s        bound a1 + b1 − s
    X = Z0 + NB         arcs leaving: A1 (a1), B2 (b2)     b(X) = s − d    bound a1 + b2 + d − s
    X = Z0 + NA         arcs leaving: A2 (a2), B1 (b1)     b(X) = s        bound a2 + b1 − s
    X = Z0 + NA + NB    arcs leaving: A2 (a2), B2 (b2)     b(X) = s − d    bound a2 + b2 + d − s

so q_L = a1 + b2 + d − s, the least by far with the inputs below (0.010 against 0.029, 0.034
and 0.053 m³/s): the cut {A1, B2}, counting S1 and DB. The two cuts that border the pump are the
first (the discharge's own part, Z0) and the last (all but the suction's part): the smaller of
those two, a2 + b2 + d − s = 0.029 m³/s, overstates the limit almost threefold. q_L is reached:
A1 passing a1 and A2 the same, B1 passing b2 + d and B2 passing b2 is a flow inside every
capacity (a1 ≤ a2, b2 + d ≤ b1). The sets holding the suction (and G) and not the discharge:
G's part alone or with NA, b = d − s, nothing leaves (A2 and B2 pass nothing back) → d − s; with
NB, b = −s, B1 passes nothing back → −s. So q_F = d − s < 0: no floor (S1 feeds DB through B1
at any pump flow).

The heads, 0 ≤ q < q_L (``LeastCut.head``): path A takes f_A = q + s − d − b2, path B the rest.
B2 is active at b2 from q = 0 (its drop h_A(f_A) − h_B(b2) ≥ STATE_MARGIN, asserted), A1 is open
(f_A below a1), A2 and B1 are open (far below their setpoints). With h_A(f) = h_L5(f) + h_L6(f) +
h_L7(f) and h_B(b2) = h_L8(b2 + d) + h_L9(b2 + d) + h_L11(b2) + h_L12(b2):

    EGL(T1) = H_R2 + h_A(q + s − d − b2)
    H_sys(q) = EGL(T1) + h_L4(q + s) + h_L2(q) + h_L1(q) − H_R1

At q = q_L, f_A = a1: A1 passes exactly its setpoint, fully open (drop 0) or active with any drop
δ ≥ 0 (fcvstatus, D9), with B2 active, so EGL(T1) = H_R2 + h_A(a1) + δ and every head

    H ≥ H_foot = H_R2 + h_A(a1) + h_L4(q_L + s) + h_L2(q_L) + h_L1(q_L) − H_R1   (``open_head``)

holds, nothing fixing the pressure between A1, B2 and the pump (S1 and DB are assigned flows,
never fixed heads, SDD §4.11): valve_at_switch, openHead H_foot, 'lower', A1 named, the one FCV
at its switch (B2 is active by more than a metre there; held open, path B's far smaller
resistance would pass more than b2, a state the rules never reach). H_sys(q) → H_foot as q → q_L.
Above q_L: beyond_limit, the cut {A1, B2} named with S1 and DB, limitFlow q_L, passedFlow a1 + b2.

The case's own solve (``LeastCut.duty``): PU on ``curve_a`` at q_L gives H_a(q_L), above H_foot by
far, so A1 and B2 are both active and PU runs at (q_L, H_a(q_L)) on the vertical (below q_L,
H_sys(q) < H_foot < H_a(q)).

B1-3: the floor mirror (``FloorMirror``)
----------------------------------------

The network (the proposal's overflow floor: a pump feeding a fixed demand, with a check-valved
line to a tank it cannot reach)::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T1:run_inlet                  T1 an ideal tee
    T1:run_outlet → L3 → D1 (assigned flow, demand d)
    T1:branch → L4 → CV (swing check, cracking 0) → L5 → R2 (H_R2)

Parts: Z0 (the discharge, L2, T1, L3, D1, L4) and G's (L5, R2, R1, L1, the suction). G injects d.
The floor: X = G's part, b = d, the arc leaving it is CV backwards (nothing) → q_F = d: the cut
{CV}, counting D1. The limit: X = Z0, CV passes any forward flow → none.

- q < d: below_floor, CV named with D1, limitFlow d, passedFlow 0.
- q = d (``FloorMirror.open_head``): CV passes no flow, open at zero flow (EGL(T1) = H_R2) or
  closed (EGL(T1) < H_R2, a reverse head), so EGL(T1) ≤ H_R2 and T1's side has no fixed pressure:
  every head

      H ≤ H_top = H_R2 + h_L2(d) + h_L1(d) − H_R1

  holds, and none above it (CV would open and pass flow, more than d through PU). That is the
  vertical at the floor, valve_at_switch with openHead H_top, 'upper', CV named, the mirror of
  1.6.3's 'lower' vertical at a flow limit (proposal §6.2 B1-3: "the floor's marker phrase (at
  this flow, the floor, )").
- q > d: CV open passing q − d (forced by continuity):

      H_sys(q) = H_R2 + h_L4(q − d) + h_CV(q − d) + h_L5(q − d) + h_L2(q) + h_L1(q) − H_R1

  with h_CV = K_CV Q|Q|/(2gA²) at L4's bore; H_sys(q) → H_top as q → d.

The case's own solve (``FloorMirror.duty``): PU on ``curve_a`` at d gives H_a(d), below H_top by
STATE_MARGIN and more, so CV is closed and PU runs at (d, H_a(d)), on the vertical below its top
(q < d is no state; above d, H_a(q) < H_a(d) < H_top < H_sys(q)).

B1-4's refusal: the floor equals the limit, but a PRV bounds the heads below (``BoundedBelow``)
--------------------------------------------------------------------------------------------------

The network (the proposal's network H2 with a PRV between TS and the suction, 250 kPa, R0 at
40 m)::

    R1 (H_R1) → L4 → CVa (swing check) → L5 → TS:branch               TS, TD ideal tees
    S1 (assigned flow, supply s) → L3 → TS:run_inlet
    TS:run_outlet → La → VP:inlet;  VP (PRV, p_VP, ideal):outlet → L1 → PU:suction
    PU (curve_a):discharge → L2 → TD:run_inlet
    TD:run_outlet → L6 → D1 (assigned flow, demand d = s)
    R0 (H_R0) → L8 → V1 (FCV c) → L7 → TD:branch

Parts: the suction's (L1 and the suction, behind VP), TS's (S1, L3, TS, L5, La), the discharge's
(L2, TD, L6, D1, L7) and G's (R1, L4, R0, L8). G injects d − s = 0. Arcs: CVa G → TS's part,
unlimited, nothing back; VP TS's part → the suction's, unlimited, nothing back; V1 G → the
discharge's part, at most c, nothing back.

- The limit: X = the discharge's part, b = −d, nothing leaves (V1 passes nothing back) → d; with
  TS's part or G added an unlimited arc leaves (VP, CVa). q_L = d: the cut {V1}, counting D1.
- The floor: X = the suction's part alone, nothing in, nothing leaves (VP back) → 0; with TS's
  part, b = s, CVa passes nothing back → s; with G too, b = s, V1 leaves with c → s − c; G without
  TS's part, CVa leaves unlimited. q_F = s = q_L: the cut {CVa}, counting S1. (The suction's
  closure through unlimited arcs, the suction's part, TS's and G, gives only s − c ≤ 0 with the
  inputs below: no floor at all.)

So every steady state has PU passing Q0 = s = d. At Q0, CVa and V1 pass no flow and VP passes Q0:
EGL(TS) ≥ H_R1 (CVa open at zero flow, or closed on a reverse head); EGL(TD) ≥ H_R0 (V1 likewise:
below H_R0 it would open and pass flow into TD, which only D1 drains); VP open, its outlet at its
inlet's EGL (ideal) at or below h_set,VP(Q0), or active, its outlet at h_set,VP(Q0) with its inlet
at or above. So EGL(VP:outlet) = min(EGL(TS) − h_La(Q0), h_set,VP(Q0)) ranges over [H_R1 −
h_La(Q0), h_set,VP(Q0)] (H_R1 − h_La below the setting), and the heads across PU that hold are

    H ≥ H_low = H_R0 + h_L2(Q0) + h_L1(Q0) − h_set,VP(Q0)              (``BoundedBelow.low_head``)

each with EGL(TD) = H_R0 + max(0, H − H_kept) and EGL(TS) = H_R1 + max(0, H_kept − H), VP active
only at H_low. Below H_low none holds at Q0, and Q0 is the only flow any steady state has. So the
floor's side is bounded: not every head holds, and the point is no 'both' (proposal §6.2 B1-4:
"the refusal reference case is a truly bounded network"). Nor may it claim 'upper', since every head
above holds (V1 closes), nor 'lower' from a head above H_low, since heads below that hold down to
H_low (D10, 1.6.3: no claim where a lower head may hold too). So the point keeps the one head its
solve finds (D10: "a point with no claim keeps the head its solve found"), and the closed form says
of it only that it lies on the ray, H ≥ H_low: which head of the ray a solve lands on is its path,
not the network's. (The API has no claim for a foot below the solved head, and the proposal leaves
that to later slices.) One head of the ray, a mark for the pins below, is the one with CVa and V1
open at zero flow and VP open,

    H_kept = H_R0 − H_R1 + h_La(Q0) + h_L1(Q0) + h_L2(Q0)               (``BoundedBelow.kept_head``)

= 20 m + 3 h(Q0, 10 m) here, H_kept − H_low = h_set,VP(Q0) + h_La(Q0) − H_R1 = 6.5 m. Grid points:
below Q0 below_floor (CVa, S1, limitFlow Q0, passedFlow 0); above Q0 beyond_limit (V1, D1, limitFlow
Q0, passedFlow 0).

The pins (``pin_curve``; proposal §6.1: "each new vertical is pinned by a /solve on a steep curve"),
the curves the derivations of slice B-engine use (``derivations_limit_verticals``): PU on a straight
curve through (Q, H_t), H_PU(Q') = H_t + b·(Q − Q'), b = 2·PIN_DROP/Q, four collinear points.

- ``LeastCut``: H_t ≥ H_foot: the only state is PU at (q_L, H_t), A1 and B2 active; H_t < H_foot:
  the root Q* in (0, q_L) of H_t + b·(q_L − Q) = H_sys(Q) (brentq), A1 open.
- ``FloorMirror``: H_t ≤ H_top: the only state is PU at (d, H_t), CV closed; H_t > H_top: the root
  Q* > d of H_t + b·(d − Q) = H_sys(Q), CV open passing Q* − d.
- ``BoundedBelow``: H_t ≥ H_low: PU at (Q0, H_t); H_t < H_low: no steady state at any flow, so
  the solve cannot converge.
"""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from typing import ClassVar

from scipy.optimize import brentq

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
    reservoir,
)
from tests.reference.derivations_limit_verticals import (
    BORE,
    FLUID_NAME,
    MU,
    NU,
    RHO,
    Order,
    pin_head,
)
from tests.reference.derivations_pumps import curve_a
from tests.reference.line import Line


def _ordered(
    order: Order, components: list[Component], connections: list[PipeConnection]
) -> tuple[list[Component], list[PipeConnection]]:
    if order == "reversed":
        return components[::-1], connections[::-1]
    return components, connections


def exact_sum(*terms: float) -> float:
    """The float nearest the exact sum of float inputs (``fractions.Fraction``): a flow limit that
    is a sum of setpoints and assigned flows, with no rounding but the last."""
    return float(sum((Fraction(t) for t in terms), Fraction(0)))


def _root_below(gap: Callable[[float], float], hi: float) -> float:
    """The root in (0, hi) of a gap positive at 0 and negative at hi (brentq)."""
    return float(brentq(gap, 0.0, hi * (1.0 - 1.0e-12), xtol=1.0e-15, rtol=1.0e-14))


# --------------------------------------------------------------------------- B1-1: LeastCut

LC_SUCTION = Line(BORE, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
LC_DISCHARGE = Line(BORE, 10.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T0:run_inlet
LC_SUPPLY = Line(BORE, 5.0)  # L3: S1 → T0:branch
LC_HEADER = Line(BORE, 5.0)  # L4: T0:run_outlet → T1:run_inlet
LC_A_IN = Line(BORE, 150.0)  # L5: T1:branch → A1:inlet
LC_A_MID = Line(BORE, 100.0)  # L6: A1:outlet → A2:inlet
LC_A_OUT = Line(BORE, 150.0, (("elbow_90_lr", 1), ("exit", 1)))  # L7: A2:outlet → RA
LC_B_IN = Line(BORE, 2.0)  # L8: T1:run_outlet → B1:inlet
LC_B_MID = Line(BORE, 2.0)  # L9: B1:outlet → TB:run_inlet
LC_DEMAND = Line(BORE, 5.0)  # L10: TB:branch → DB
LC_B_ON = Line(BORE, 2.0)  # L11: TB:run_outlet → B2:inlet
LC_B_OUT = Line(BORE, 3.0, (("exit", 1),))  # L12: B2:outlet → RB
LC_PATH_A = (LC_A_IN, LC_A_MID, LC_A_OUT)

LC_H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
LC_H_R2 = 20.0
"""m: RA's and RB's head (elevation 17, level 3 m)."""
LC_A1 = 0.012
"""m³/s: A1's setpoint a1 (test input); the small valve of path A, next to the pump."""
LC_A2 = 0.031
"""m³/s: A2's setpoint a2, the large valve of path A, next to RA."""
LC_B1 = 0.031
"""m³/s: B1's setpoint b1, the large valve of path B, next to the pump."""
LC_B2 = 0.004
"""m³/s: B2's setpoint b2, the small valve of path B, next to RB."""
LC_SUPPLY_FLOW = 0.009
"""m³/s: S1's supply s (test input)."""
LC_DEMAND_FLOW = 0.003
"""m³/s: DB's demand d (test input). q_L = a1 + b2 + d − s = 0.010 m³/s lies between two flows
of the default grid (0 to 1.2 × 0.04 × 1 = 0.048 m³/s, 41 points, steps of 0.0012: 0.0096 and
0.0108); the smaller of the two bordering cuts, 0.029, between 0.0288 and 0.0300."""


@dataclass(frozen=True)
class LeastCut:
    """Network B1-1 (module docstring)."""

    a1: float = LC_A1
    a2: float = LC_A2
    b1: float = LC_B1
    b2: float = LC_B2
    s: float = LC_SUPPLY_FLOW
    d: float = LC_DEMAND_FLOW

    switch_id: ClassVar[str] = "A1"
    cut_ids: ClassVar[tuple[str, ...]] = ("A1", "B2")
    node_ids: ClassVar[tuple[str, ...]] = ("DB", "S1")

    @property
    def limit(self) -> float:
        """q_L = a1 + b2 + d − s, the least of the four cuts (module docstring), exactly."""
        return exact_sum(self.a1, self.b2, self.d, -self.s)

    def cut_bounds(self) -> dict[str, float]:
        """c⁺(X) − b(X) of every set X holding the discharge and not the suction, by the valves
        whose arcs leave it (module docstring's table), each exactly."""
        return {
            "A1+B1": exact_sum(self.a1, self.b1, -self.s),
            "A1+B2": exact_sum(self.a1, self.b2, self.d, -self.s),
            "A2+B1": exact_sum(self.a2, self.b1, -self.s),
            "A2+B2": exact_sum(self.a2, self.b2, self.d, -self.s),
        }

    def bordering_bound(self) -> float:
        """The smaller of the two cuts that border the pump: the discharge's own part (A1, B1)
        and all but the suction's (A2, B2)."""
        bounds = self.cut_bounds()
        return min(bounds["A1+B1"], bounds["A2+B2"])

    @property
    def passed(self) -> float:
        """a1 + b2: what the least cut's FCVs pass that way together."""
        return exact_sum(self.a1, self.b2)

    def fcvs(self) -> list[ControlValve]:
        return [
            control_valve("A1", 1.0, "fcv", self.a1),
            control_valve("A2", 1.0, "fcv", self.a2),
            control_valve("B1", 1.0, "fcv", self.b1),
            control_valve("B2", 1.0, "fcv", self.b2),
        ]

    def project(self, duty_curve: PumpCurve | None = None, order: Order = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default: it sets the default
        range, 0 to 0.048 m³/s), its components and connections in ``order``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, duty.id),
            ideal_tee("T0", 1.0),
            assigned_flow("S1", 1.0, -self.s),
            ideal_tee("T1", 1.0),
            *self.fcvs(),
            reservoir("RA", 17.0, 3.0),
            ideal_tee("TB", 1.0),
            assigned_flow("DB", 1.0, self.d),
            reservoir("RB", 17.0, 3.0),
        ]
        connections = [
            LC_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            LC_DISCHARGE.connect("L2", "PU:discharge", "T0:run_inlet"),
            LC_SUPPLY.connect("L3", "S1:port_1", "T0:branch"),
            LC_HEADER.connect("L4", "T0:run_outlet", "T1:run_inlet"),
            LC_A_IN.connect("L5", "T1:branch", "A1:inlet"),
            LC_A_MID.connect("L6", "A1:outlet", "A2:inlet"),
            LC_A_OUT.connect("L7", "A2:outlet", "RA:port_1"),
            LC_B_IN.connect("L8", "T1:run_outlet", "B1:inlet"),
            LC_B_MID.connect("L9", "B1:outlet", "TB:run_inlet"),
            LC_DEMAND.connect("L10", "TB:branch", "DB:port_1"),
            LC_B_ON.connect("L11", "TB:run_outlet", "B2:inlet"),
            LC_B_OUT.connect("L12", "B2:outlet", "RB:port_1"),
        ]
        components, connections = _ordered(order, components, connections)
        return make_project(
            f"ref-least-cut-{order.replace(' ', '-')}",
            "Crossed FCVs on two parallel paths, a supply at the header and a demand on path B",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[duty],
        )

    @staticmethod
    def path_a(f: float) -> float:
        """h_A(f) = h_L5(f) + h_L6(f) + h_L7(f): path A's EGL drop T1 → RA, A1 and A2 open
        (ideal, no loss)."""
        return sum(line.head_loss(f, NU) for line in LC_PATH_A)

    def path_b(self) -> float:
        """h_B(b2) = h_L8(b2 + d) + h_L9(b2 + d) + h_L11(b2) + h_L12(b2): path B's EGL drop
        T1 → RB with B2 fully open passing b2 (B1 open, ideal)."""
        upstream = self.b2 + self.d
        return (
            LC_B_IN.head_loss(upstream, NU)
            + LC_B_MID.head_loss(upstream, NU)
            + LC_B_ON.head_loss(self.b2, NU)
            + LC_B_OUT.head_loss(self.b2, NU)
        )

    def path_a_flow(self, q: float) -> float:
        """f_A = q + s − d − b2: path A's flow with B2 active at b2."""
        return q + self.s - self.d - self.b2

    @staticmethod
    def pump_lines(q: float) -> float:
        """h_L1(q) + h_L2(q): the forced flow's own lines, R1 → PU → T0."""
        return LC_SUCTION.head_loss(q, NU) + LC_DISCHARGE.head_loss(q, NU)

    def head(self, q: float) -> float:
        """H_sys(q) = H_R2 + h_A(q + s − d − b2) + h_L4(q + s) + h_L2(q) + h_L1(q) − H_R1,
        0 ≤ q ≤ q_L (at q_L, A1 fully open)."""
        if q > self.limit:
            raise ValueError(f"q {q} is above the limit {self.limit}")
        egl_t1 = LC_H_R2 + self.path_a(self.path_a_flow(q))
        return egl_t1 + LC_HEADER.head_loss(q + self.s, NU) + self.pump_lines(q) - LC_H_R1

    def open_head(self) -> float:
        """H_foot = H_sys(q_L): A1 fully open at its setpoint, B2 active."""
        return self.head(self.limit)

    def b2_drop(self, q: float) -> float:
        """B2's drop EGL_in − EGL_out = h_A(f_A) − h_B(b2), passing b2 (K = 0: hml = 0)."""
        return self.path_a(self.path_a_flow(q)) - self.path_b()

    def a1_drop(self, head: float) -> float:
        """A1's drop at q_L with the head ``head`` across PU: head − H_foot."""
        return head - self.open_head()

    def _valve_ports(self, q: float, a1_drop: float) -> dict[str, tuple[float, float, float]]:
        """Each FCV's (flow, EGL_in, EGL_out) at the forced flow q (A1 passing f_A with
        ``a1_drop``, B2 passing b2)."""
        f_a = self.path_a_flow(q)
        a2_out = LC_H_R2 + LC_A_OUT.head_loss(f_a, NU)
        a1_out = a2_out + LC_A_MID.head_loss(f_a, NU)
        egl_t1 = a1_out + a1_drop + LC_A_IN.head_loss(f_a, NU)
        upstream = self.b2 + self.d
        b1_in = egl_t1 - LC_B_IN.head_loss(upstream, NU)
        tb = b1_in - LC_B_MID.head_loss(upstream, NU)
        b2_in = tb - LC_B_ON.head_loss(self.b2, NU)
        b2_out = LC_H_R2 + LC_B_OUT.head_loss(self.b2, NU)
        return {
            "A1": (f_a, a1_out + a1_drop, a1_out),
            "A2": (f_a, a2_out, a2_out),
            "B1": (upstream, b1_in, b1_in),
            "B2": (self.b2, b2_in, b2_out),
        }

    def state_problem(self, q: float) -> str | None:
        """None when, at the forced flow 0 ≤ q < q_L, B2 is active at b2 and A1, A2 and B1 open
        by fcvstatus (each with STATE_MARGIN: B2's drop, A1's flow below its setpoint), and every
        line carrying flow is turbulent (Crane K, design §2.3)."""
        f_a = self.path_a_flow(q)
        flows = [
            (q + self.s, LC_HEADER),
            (self.s, LC_SUPPLY),
            (self.d, LC_DEMAND),
            (self.b2 + self.d, LC_B_IN),
            (self.b2 + self.d, LC_B_MID),
            (self.b2, LC_B_ON),
            (self.b2, LC_B_OUT),
            *((f_a, line) for line in LC_PATH_A),
        ]
        if q > 0.0:
            flows += [(q, LC_SUCTION), (q, LC_DISCHARGE)]
        for flow, line in flows:
            dv.require_regime(flow, line.d, NU, "turbulent")
        states = {"A1": "open", "A2": "open", "B1": "open", "B2": "active"}
        problems = []
        for valve in self.fcvs():
            flow, h_in, h_out = self._valve_ports(q, 0.0)[valve.id]
            problem = el.valve_state_problem(
                valve, states[valve.id], flow, h_in, h_out, RHO, el.STATE_MARGIN, BORE, BORE
            )
            if problem is not None:
                problems.append(f"{valve.id} {problem}")
        return "; ".join(problems) or None

    def held_problem(self, head: float) -> str | None:
        """None when a head across PU at q_L is held by A1 and B2 both active, A1's drop
        head − H_foot at least STATE_MARGIN (A2, B1 open)."""
        drop = self.a1_drop(head)
        states = {"A1": "active", "A2": "open", "B1": "open", "B2": "active"}
        problems = []
        for valve in self.fcvs():
            flow, h_in, h_out = self._valve_ports(self.limit, drop)[valve.id]
            problem = el.valve_state_problem(
                valve, states[valve.id], flow, h_in, h_out, RHO, el.STATE_MARGIN, BORE, BORE
            )
            if problem is not None:
                problems.append(f"{valve.id} {problem}")
        return "; ".join(problems) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (q_L, H_a(q_L)), A1 and B2 active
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

    def pin_flow(self, pinned: float) -> float:
        """The forced-flow root Q* in (0, q_L) of H_t + b·(q_L − Q) = H_sys(Q) for PU on
        ``pin_curve(q_L, pinned)`` with H_t = ``pinned`` below H_foot (brentq), its states
        checked there (``state_problem``)."""
        if pinned >= self.open_head():
            raise ValueError("at or above the foot the pin holds at q_L")

        def gap(q: float) -> float:
            return pin_head(self.limit, pinned, q) - self.head(q)

        q_star = _root_below(gap, self.limit)
        problem = self.state_problem(q_star)
        if problem is not None:
            raise ValueError(problem)
        return q_star


# --------------------------------------------------------------------------- B1-3: FloorMirror

FM_SUCTION = Line(BORE, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
FM_DISCHARGE = Line(BORE, 10.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T1:run_inlet
FM_DEMAND = Line(BORE, 10.0)  # L3: T1:run_outlet → D1
FM_OVERFLOW_IN = Line(BORE, 4.0)  # L4: T1:branch → CV:inlet
FM_OVERFLOW_OUT = Line(BORE, 20.0, (("elbow_90_lr", 2), ("exit", 1)))  # L5: CV:outlet → R2

FM_H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
FM_H_R2 = 60.0
"""m: R2's head (elevation 57, level 3 m): the tank the pump cannot reach on its own curve."""
FM_DEMAND_FLOW = 0.015
"""m³/s: D1's demand d (test input), the floor; between two flows of the default grid (0 to
0.048 m³/s, steps of 0.0012: 0.0144 and 0.0156)."""


@dataclass(frozen=True)
class FloorMirror:
    """Network B1-3 (module docstring)."""

    d: float = FM_DEMAND_FLOW

    element_id: ClassVar[str] = "CV"
    node_ids: ClassVar[tuple[str, ...]] = ("D1",)

    @property
    def floor(self) -> float:
        """q_F = d: G's part injects d, and CV passes nothing back (module docstring)."""
        return self.d

    @staticmethod
    def check() -> CheckValve:
        return check_valve("CV", 1.0, "check")

    def project(self, duty_curve: PumpCurve | None = None, order: Order = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default), in ``order``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, duty.id),
            ideal_tee("T1", 1.0),
            assigned_flow("D1", 1.0, self.d),
            self.check(),
            reservoir("R2", 57.0, 3.0),
        ]
        connections = [
            FM_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            FM_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            FM_DEMAND.connect("L3", "T1:run_outlet", "D1:port_1"),
            FM_OVERFLOW_IN.connect("L4", "T1:branch", "CV:inlet"),
            FM_OVERFLOW_OUT.connect("L5", "CV:outlet", "R2:port_1"),
        ]
        components, connections = _ordered(order, components, connections)
        return make_project(
            f"ref-floor-mirror-{order.replace(' ', '-')}",
            "A pump feeding a demand, with a check-valved overflow to a tank it cannot reach",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[duty],
        )

    @staticmethod
    def check_k() -> float:
        """CV's K at its inlet pipe's bore: ``K_swing_check_valve_Crane(D)``."""
        return el.valve_k("check", None, BORE)

    @staticmethod
    def pump_lines(q: float) -> float:
        """h_L1(q) + h_L2(q)."""
        return FM_SUCTION.head_loss(q, NU) + FM_DISCHARGE.head_loss(q, NU)

    def overflow(self, q_o: float) -> float:
        """h_L4 + h_CV + h_L5 at the overflow's flow q_o ≥ 0, CV open."""
        return (
            FM_OVERFLOW_IN.head_loss(q_o, NU)
            + el.valve_loss(self.check_k(), q_o, BORE)
            + FM_OVERFLOW_OUT.head_loss(q_o, NU)
        )

    def head(self, q: float) -> float:
        """H_sys(q) = H_R2 + [h_L4 + h_CV + h_L5](q − d) + h_L2(q) + h_L1(q) − H_R1, q > d."""
        if not q > self.d:
            raise ValueError(f"q {q} is not above the floor {self.d}")
        return FM_H_R2 + self.overflow(q - self.d) + self.pump_lines(q) - FM_H_R1

    def open_head(self) -> float:
        """H_top = H_R2 + h_L2(d) + h_L1(d) − H_R1: the top of the heads that hold at q = d,
        CV open at zero flow ('upper')."""
        return FM_H_R2 + self.pump_lines(self.d) - FM_H_R1

    def state_problem(self, q: float) -> str | None:
        """None when, at a forced flow q > d, every line carrying flow is turbulent (Crane K,
        design §2.3) and CV is open passing q − d by its rule (margin 0: open is the only state
        that passes the forward flow continuity needs)."""
        q_o = q - self.d
        for flow, line in (
            (q, FM_SUCTION),
            (q, FM_DISCHARGE),
            (self.d, FM_DEMAND),
            (q_o, FM_OVERFLOW_IN),
            (q_o, FM_OVERFLOW_OUT),
        ):
            dv.require_regime(flow, line.d, NU, "turbulent")
        loss = el.valve_loss(self.check_k(), q_o, BORE)
        problem = el.valve_state_problem(self.check(), "open", q_o, loss, 0.0, RHO, 0.0)
        return None if problem is None else f"CV {problem}"

    def closed_problem(self, head: float) -> str | None:
        """None when a head across PU at q = d leaves CV closed by its rule with STATE_MARGIN
        (EGL(T1) = head − h_L2(d) − h_L1(d) + H_R1 below H_R2), D1's and PU's lines turbulent."""
        for line in (FM_SUCTION, FM_DISCHARGE, FM_DEMAND):
            dv.require_regime(self.d, line.d, NU, "turbulent")
        egl_t1 = head - self.pump_lines(self.d) + FM_H_R1
        problem = el.valve_state_problem(
            self.check(), "closed", 0.0, egl_t1, FM_H_R2, RHO, el.STATE_MARGIN
        )
        return None if problem is None else f"CV {problem}"

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (d, H_a(d)), CV closed
        (``closed_problem``), PU running clearly below its shutoff head."""
        head = el.pump_head(curve_a(), 1.0, self.d)
        problem = self.closed_problem(head)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", self.d, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return self.d, head

    def pin_flow(self, pinned: float) -> float:
        """The forced-flow root Q* > d of H_t + b·(d − Q) = H_sys(Q) for PU on
        ``pin_curve(d, pinned)`` with H_t = ``pinned`` above H_top (brentq), CV open there."""
        if pinned <= self.open_head():
            raise ValueError("at or below the top the pin holds at d")

        def gap(q: float) -> float:
            return pin_head(self.d, pinned, q) - self.head(q)

        q_star = float(
            brentq(gap, self.d * (1.0 + 1.0e-12), 2.0 * self.d, xtol=1.0e-15, rtol=1.0e-14)
        )
        problem = self.state_problem(q_star)
        if problem is not None:
            raise ValueError(problem)
        return q_star


# --------------------------------------------------------------------------- B1-4: BoundedBelow

BB_RESERVOIR_IN = Line(BORE, 3.0, (("entrance_sharp", 1),))  # L4: R1 → CVa:inlet
BB_CHECK_OUT = Line(BORE, 3.0)  # L5: CVa:outlet → TS:branch
BB_SUPPLY = Line(BORE, 5.0)  # L3: S1 → TS:run_inlet
BB_PRV_IN = Line(BORE, 10.0)  # La: TS:run_outlet → VP:inlet
BB_SUCTION = Line(BORE, 10.0)  # L1: VP:outlet → PU:suction
BB_DISCHARGE = Line(BORE, 10.0)  # L2: PU:discharge → TD:run_inlet
BB_DEMAND = Line(BORE, 5.0)  # L6: TD:run_outlet → D1
BB_FCV_OUT = Line(BORE, 3.0)  # L7: V1:outlet → TD:branch
BB_FCV_IN = Line(BORE, 3.0, (("entrance_sharp", 1),))  # L8: R0 → V1:inlet

BB_H_R1 = 20.0
"""m: R1's head (elevation 17, level 3 m; test inputs), the suction side's tank behind CVa."""
BB_H_R0 = 40.0
"""m: R0's head (elevation 37, level 3 m), the discharge side's tank behind V1."""
BB_FLOW = 0.021
"""m³/s: S1's supply and D1's demand, Q0 (test inputs): the floor and the limit; between two
flows of the default grid (0 to 0.048 m³/s, steps of 0.0012: 0.0204 and 0.0216)."""
BB_PRV_SETTING = 2.5e5
"""Pa (gauge): VP's setpoint (test input): h_set,VP(Q0) = 0 + 2.5·10⁵/(998 g) + v²/(2g) =
25.88 m at its outlet port (elevation 0)."""
BB_FCV_SETPOINT = 0.05
"""m³/s: V1's setpoint c (test input), above Q0: the suction's closure gives no floor."""


@dataclass(frozen=True)
class BoundedBelow:
    """Network H2 with a PRV between TS and the suction (module docstring)."""

    q0: float = BB_FLOW
    p_vp: float = BB_PRV_SETTING
    c: float = BB_FCV_SETPOINT

    limit_id: ClassVar[str] = "V1"
    floor_id: ClassVar[str] = "CVa"
    limit_nodes: ClassVar[tuple[str, ...]] = ("D1",)
    floor_nodes: ClassVar[tuple[str, ...]] = ("S1",)

    @property
    def limit(self) -> float:
        """q_L = d = Q0 (module docstring)."""
        return self.q0

    @property
    def floor(self) -> float:
        """q_F = s = Q0 (module docstring)."""
        return self.q0

    def closure_floor(self) -> float:
        """s − c: the floor the suction's closure through unlimited arcs gives (TS's part, the
        suction's and G, V1 leaving with c)."""
        return exact_sum(self.q0, -self.c)

    @staticmethod
    def check() -> CheckValve:
        return check_valve("CVa", 1.0, "check")

    def prv(self) -> ControlValve:
        return control_valve("VP", 0.0, "prv", self.p_vp)

    def fcv(self) -> ControlValve:
        return control_valve("V1", 1.0, "fcv", self.c)

    def project(self, duty_curve: PumpCurve | None = None, order: Order = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default), in ``order``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            reservoir("R1", 17.0, 3.0),
            self.check(),
            ideal_tee("TS", 1.0),
            assigned_flow("S1", 1.0, -self.q0),
            self.prv(),
            pump("PU", 0.5, duty.id),
            ideal_tee("TD", 1.0),
            assigned_flow("D1", 1.0, self.q0),
            self.fcv(),
            reservoir("R0", 37.0, 3.0),
        ]
        connections = [
            BB_RESERVOIR_IN.connect("L4", "R1:port_1", "CVa:inlet"),
            BB_CHECK_OUT.connect("L5", "CVa:outlet", "TS:branch"),
            BB_SUPPLY.connect("L3", "S1:port_1", "TS:run_inlet"),
            BB_PRV_IN.connect("La", "TS:run_outlet", "VP:inlet"),
            BB_SUCTION.connect("L1", "VP:outlet", "PU:suction"),
            BB_DISCHARGE.connect("L2", "PU:discharge", "TD:run_inlet"),
            BB_DEMAND.connect("L6", "TD:run_outlet", "D1:port_1"),
            BB_FCV_OUT.connect("L7", "V1:outlet", "TD:branch"),
            BB_FCV_IN.connect("L8", "R0:port_1", "V1:inlet"),
        ]
        components, connections = _ordered(order, components, connections)
        return make_project(
            f"ref-bounded-below-{order.replace(' ', '-')}",
            "A supply through a PRV to a pump feeding a demand; check-valved and FCV tanks",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[duty],
        )

    def setting_head(self) -> float:
        """h_set,VP(Q0) = z_VP + p_VP/(ρg) + v_L1(Q0)²/(2g) at VP's outlet port."""
        z = el.port_elevation(self.prv(), "outlet")
        return el.setpoint_head(z, self.p_vp, RHO, self.q0, BB_SUCTION.d)

    def kept_head(self) -> float:
        """H_kept = H_R0 − H_R1 + h_La(Q0) + h_L1(Q0) + h_L2(Q0): CVa, V1 and VP open."""
        lines = sum(line.head_loss(self.q0, NU) for line in (BB_PRV_IN, BB_SUCTION, BB_DISCHARGE))
        return BB_H_R0 - BB_H_R1 + lines

    def low_head(self) -> float:
        """H_low = H_R0 + h_L2(Q0) + h_L1(Q0) − h_set,VP(Q0): the lowest head that holds, VP
        active at its setting."""
        lines = BB_SUCTION.head_loss(self.q0, NU) + BB_DISCHARGE.head_loss(self.q0, NU)
        return BB_H_R0 + lines - self.setting_head()

    def held_problem(self, head: float) -> str | None:
        """None when a head across PU at Q0 holds with VP open by STATE_MARGIN, the valve that
        passes no flow on the side that moves closed by STATE_MARGIN (CVa below H_kept, V1
        above it; at H_kept both are open at zero flow) and every line carrying flow turbulent:
        EGL(TS) = H_R1 + max(0, H_kept − head), EGL(TD) = H_R0 + max(0, head − H_kept)."""
        for line in (BB_SUPPLY, BB_PRV_IN, BB_SUCTION, BB_DISCHARGE, BB_DEMAND):
            dv.require_regime(self.q0, line.d, NU, "turbulent")
        rise = head - self.kept_head()
        egl_ts = BB_H_R1 + max(0.0, -rise)
        egl_td = BB_H_R0 + max(0.0, rise)
        h_in = egl_ts - BB_PRV_IN.head_loss(self.q0, NU)
        problems = []
        prv = el.valve_state_problem(
            self.prv(), "open", self.q0, h_in, h_in, RHO, el.STATE_MARGIN, BORE, BORE
        )
        if prv is not None:
            problems.append(f"VP {prv}")
        if rise < 0.0:
            cva = el.valve_state_problem(
                self.check(), "closed", 0.0, BB_H_R1, egl_ts, RHO, el.STATE_MARGIN
            )
            if cva is not None:
                problems.append(f"CVa {cva}")
        if rise > 0.0:
            v1 = el.valve_state_problem(
                self.fcv(), "closed", 0.0, BB_H_R0, egl_td, RHO, el.STATE_MARGIN, BORE, BORE
            )
            if v1 is not None:
                problems.append(f"V1 {v1}")
        return "; ".join(problems) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (Q0, H_a(Q0)), above H_kept (V1 closed,
        ``held_problem``), PU running clearly below its shutoff head."""
        head = el.pump_head(curve_a(), 1.0, self.q0)
        problem = self.held_problem(head)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", self.q0, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return self.q0, head
