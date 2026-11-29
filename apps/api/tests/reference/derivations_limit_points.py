"""Closed forms for two limit points (docs/proposals/loose-ends.md §2 SC-3 and SC-4; CLAUDE.md
D4, D6, D9, D10, D21; proposal open-defects-2.md §3 C3, §7): a system curve's point at its flow
limit where the one-way element across the cut passes no flow (SC-3: a check valve or FCV open
at zero flow, a PRV or PSV at its setting, and a part whose rise would move a PRV, where only a
segment of heads holds), and the group system curve's limit point at an FCV's setpoint (SC-4).

Written from the proposals, the models (``models/api.py``, ``models/pump_groups.py``) and the
contract by a tester who did not read ``services/``; nothing here imports
``opensolve_pipe.services``. The laws are the suite's own: ``line.Line`` (Darcy–Weisbach,
f from ``fluids.friction.Colebrook`` (Colebrook 1939, the closed-form Lambert-W solution, design
§2.1), the fitting K from the ``fluids.fittings`` functions ``line.FITTING_SOURCES`` names);
``element_laws.pump_head`` (the PCHIP curve with the affinity laws, design §2.2);
``element_laws.default_valve_k`` (a swing check valve's K is
``fluids.fittings.K_swing_check_valve_Crane(D)``, Crane TP-410 2009 via fluids 1.3.1, at its
inlet pipe's bore; an FCV without a resistance is ideal, K = 0 fully open);
``element_laws.valve_state_problem`` (the status rules of design §5.2 and §5.3 in EGL form,
EPANET 2.2 fcvstatus for the FCV, our FCV closing on reverse head). Ideal tees hold one EGL at
their three ports (lossModel 'ideal', "as EPANET models junctions"). Every pipe, elevation,
level, curve point, demand and setpoint is a test input.

SC-3: a pump feeding a fixed demand with a standby source behind a one-way element
-----------------------------------------------------------------------------------

The **standby** network (``standby``)::

    R1 (H_R1) → L1 → PU (curve_a, speed 1) → L2 → T1:run_inlet        T1 an ideal tee
    T1:run_outlet → L3 → D1 (assigned flow, demand d)
    R0 (H_R0) → L4 → V:inlet;  V:outlet → L5 → T1:branch            V the standby element

with V a swing check valve CV1 (cracking pressure 0) or an ideal FCV V1 at q_v. With PU
replaced by a forced flow q (CLAUDE.md D10), continuity at T1 with D1 withdrawing d (TSD §4.8)
gives V's flow, R0 → T1, as q_s = d − q, and the EGLs follow without iteration:

    EGL(PU:suction)   = H_R1 − h_L1(q)
    EGL(T1)           = H_R0 − h_L4(q_s) − h_V(q_s) − h_L5(q_s)
    EGL(PU:discharge) = EGL(T1) + h_L2(q)
    H_sys(q)          = H_R0 − H_R1 + h_L1(q) + h_L2(q) − [h_L4 + h_V + h_L5](d − q)

with h_V = K_cv q_s|q_s|/(2gA²) for CV1 open (``element_laws.valve_loss``) and 0 for an ideal
FCV open. D1's line L3 carries d whatever q is and does not enter H_sys (D1 fixes no head).

CV1 (D9: closes on reverse flow; design §5.2's open and closed rules):

- q < d: q_s > 0 into T1, CV1 open: the only state that supplies D1, so H_sys(q) as above.
- q = d (the flow limit): q_s = 0. CV1 is open at zero flow (no loss, EGL(T1) = H_R0: L4 and
  L5 lose nothing at zero flow) or closed, which its rule allows while the head across it,
  H_R0 − EGL(T1), stays below its cracking head 0: EGL(T1) ≥ H_R0. Closing CV1 leaves T1's side
  (T1, L2, L3, D1 and PU's discharge) with nothing fixing its pressure: D1 is an assigned flow,
  never a fixed head (SDD §4.11), and PU is the forced flow. So every head

      H ≥ H_open(d) = H_R0 − H_R1 + h_L1(d) + h_L2(d)

  holds at q = d (CV1's own loss zero at zero flow): the head is undetermined, the contract's
  valve_at_switch with openHead = H_open(d), openHeadBound 'lower', CV1 named
  (``standby_open_head``). H_sys(q) → H_open(d) as q → d from below (the branch's losses
  vanish with its flow), so the vertical stands on the curve's end.
- q > d: CV1 would pass d − q < 0, reverse: every way from PU's discharge back to its suction
  passes CV1 against its flow (or D1, withdrawing d), so no steady state carries q: beyond_limit
  with limitFlow d, passedFlow 0, CV1 and D1 named (the 1.6.2 rule, unchanged).
- No floor: CV1 passes any forward flow, so every q < d up to the range's start is carried.

V1, an ideal FCV at q_v < d (D9: fcvstatus in EGL form, open below its setpoint with no loss,
active at it with a drop δ ≥ its open loss 0, closed on reverse head):

- d − q_v < q < d: V1 open, H_sys(q) as above with h_V = 0;
- q = d: V1 passes nothing, open at zero flow or closed on reverse head: every H ≥ H_open(d),
  the same bound as CV1's (valve_at_switch, 'lower', V1 named);
- q = d − q_v (the floor): V1 passes exactly q_v, open or active with any δ ≥ 0, so
  EGL(T1) ≤ H_R0 − h_L4(q_v) − h_L5(q_v) and every H ≤ H_sys(d − q_v) holds (valve_at_switch,
  'upper': the 1.6.2 rule for a valve beside the pump feeding a demand, unchanged);
- q < d − q_v: below_floor; q > d: beyond_limit, as above.

The case's own solve (``standby_duty``): with CV1 closed, PU is D1's only source, so it passes
exactly d, on its curve at H₀(d); EGL(T1) = H_R1 − h_L1(d) + H₀(d) − h_L2(d), and CV1's rule
keeps it closed while EGL(T1) − H_R0 clears STATE_MARGIN (asserted). The operating point
(d, H₀(d)) lies H₀(d) − H_open(d) above the foot of the vertical, on it: the chart's curve meets
the solve (loose-ends §2 SC-3).

The **held** network (``held``, the negative case: a fixed head holds CV1's far side, the side
toward PU): D1's line is split by a second ideal tee T2 with a reservoir R3 (or an ideal
reference node N3) on its branch::

    T1:run_outlet → L3a → T2:run_inlet;  T2:run_outlet → L3b → D1;  R3 (H_3) → L6 → T2:branch

R3's head is H_3 = z + level, N3's H_3 = z_port + p/(ρg) (design §1.2: a body of liquid at rest
at its gauge pressure, g = ``fluids.constants.g``), each about ``HELD_MARGIN`` above H_R0. Now
R3 (N3) takes or gives any flow, so nothing limits the forced flow: no flow limit, no limit
point. CV1 stays closed at every flow of the range (its rule, checked with STATE_MARGIN at each
flow), R3 supplying d − q (taking q − d above d):

    EGL(T2) = H_3 − h_L6(d − q),   EGL(T1) = EGL(T2) + h_L3a(q)
    H_sys(q) = H_3 − H_R1 + h_L1(q) + h_L2(q) + h_L3a(q) − h_L6(d − q)

and at q = d, CV1 passing no flow, one head: H_sys(d) = H_3 − H_R1 + h_L1(d) + h_L2(d) +
h_L3a(d) (``held_head``). Closing CV1 leaves R3 (N3) fixing T1's side, so the head stays single.

SC-3 at a setting, and a part whose rise would move a valve
-----------------------------------------------------------

The cases the first build of 1.6.3 missed or got wrong (loose-ends.md §2, "As built (A1,
2026-11-28, METHOD_VERSION 1.6.3)": the setting case, and the segment ``_free_to_move`` guards).
A PRV's or PSV's setpoint is the gauge static pressure at its outlet (PRV) or inlet (PSV) port
(``ControlValve``; CLAUDE.md D4: gauge at the edges, so the EGL is z + p/(ρg) + v²/(2g) on the
same gauge datum as a reservoir's free surface, no atmospheric term). Its setting head is
``element_laws.setpoint_head``: h_set(Q) = z_port + p_set/(ρg) + v(Q)²/(2g), v on the pipe at that
port (design §5.3), so h_set(0) = z_port + p_set/(ρg). The status rules are EPANET 2.2 prvstatus
and psvstatus in EGL form (``element_laws.valve_state_problem``); both valves here are ideal (K =
0 fully open, ``element_laws.default_valve_k``).

The **PRV standby** network (``PrvStandby``, network B): the standby network with an ideal PRV
V1 at p_set (``PRV_SETTING``) in CV1's place and R0 at H_R0' = 20 m (``PRV_R0_HEAD``)::

    R1 (H_R1) → L1 → PU → L2 → T1:run_inlet;  T1:run_outlet → L3 → D1 (demand d)
    R0 (H_R0') → L4 → V1:inlet;  V1:outlet → L5 → T1:branch

- q < d: V1 passes q_s = d − q. Its inlet, H_R0' − h_L4(q_s), lies far above h_set(q_s), so
  prvstatus makes it active (asserted with STATE_MARGIN), its outlet held at h_set(q_s):
  EGL(T1) = h_set(q_s) − h_L5(q_s) and H_sys(q) = h_set(q_s) − h_L5(q_s) − H_R1 + h_L1(q) +
  h_L2(q) (``PrvStandby.head``).
- q = d: V1 passes nothing, and L4 and L5 lose nothing. Open at zero flow would put EGL(T1) =
  H_R0' > h_set(0), which prvstatus's open rule forbids; active at zero flow holds its outlet,
  and so T1, at h_set(0) with its inlet at H_R0' above it; closed holds any EGL(T1) ≥ h_set(0)
  (its closed rule turns it active only while its outlet lies below h_set, open only while its
  inlet does). Below h_set(0), V1 would pass flow into T1. Closing V1 leaves T1's side with
  nothing fixing its pressure (D1 an assigned flow, PU the forced flow), so every head

      H ≥ H_set(d) = h_set(0) − H_R1 + h_L1(d) + h_L2(d),   h_set(0) = z_V1 + p_set/(ρg)

  holds at q = d (``PrvStandby.open_head``): valve_at_switch, openHead H_set(d), 'lower', V1
  named, at its setting passing no flow. H_sys(q) → H_set(d) as q → d (v and h_L5 vanish).
- q > d: V1 would pass reverse flow: beyond_limit, V1 and D1, limitFlow d, passedFlow 0. No floor.

Its own solve (``PrvStandby.duty``): PU passing d alone at H₀(d) puts EGL(T1) far above h_set(0),
so V1 is closed (its rule, STATE_MARGIN) and the duty (d, H₀(d)) lies on the vertical.

The **suction PSV** network (``SuctionPsv``, network P2): an assigned supply S1 feeds PU's
suction, and an ideal PSV V1 at p_set spills the rest to a low reservoir::

    S1 (supply d) → LS1 → TS:run_inlet;  TS:run_outlet → LS2 → PU:suction
    PU:discharge → LS3 → R2 (H_R2 = 30 m);  TS:branch → LS4 → V1:inlet;  V1:outlet → LS5 → R3 (10 m)

With PU forced to q, continuity at TS gives V1's flow q_s = d − q (LS1 carries d whatever q is).

- q < d: V1's outlet, H_R3 + h_LS5(q_s), lies far below h_set(q_s), so psvstatus makes it active
  (asserted), its inlet held at h_set(q_s): EGL(TS) = h_set(q_s) + h_LS4(q_s), and H_sys(q) =
  H_R2 + h_LS3(q) + h_LS2(q) − h_set(q_s) − h_LS4(q_s) (``SuctionPsv.head``).
- q = d: V1 passes nothing. Active at zero flow holds TS at h_set(0); closed holds any EGL(TS) ≤
  h_set(0) (psvstatus turns it active only once its inlet reaches h_set); open at zero flow would
  put EGL(TS) = H_R3, below h_set, which its open rule forbids. Closing V1 leaves the suction's
  side (S1, TS, PU's suction) with nothing fixing its pressure, and lowering it raises the head:

      H ≥ H_set(d) = H_R2 − h_set(0) + h_LS2(d) + h_LS3(d),   h_set(0) = z_V1 + p_set/(ρg)

  (``SuctionPsv.open_head``): valve_at_switch, 'lower', V1 named, at its setting passing no flow.
- q > d: V1 would pass reverse flow: beyond_limit, V1 and S1, limitFlow d, passedFlow 0. No floor.

The **supplied standby** network (``SuppliedStandby``, network Q1, the bounded negative): the
standby network with CV1, D1's line split by an ideal tee T2 (L3a, L3b as in ``held``), and an
assigned supply S3 (s) feeding T2 through an ideal PRV VP at p_VP::

    S3 (supply s) → L7 → VP:inlet;  VP:outlet → L8 → T2:branch

D1 takes d, S3 brings s, so CV1 passes q_c = d − s − q and the limit is q_L = d − s (CV1 named,
D1 and S3 the assigned flows the bound counts). L3a carries q, L3b d, L7 and L8 s. Below the limit,
CV1 open: H_sys(q) = H_R0 − H_R1 + h_L1(q) + h_L2(q) − [h_L4 + h_CV + h_L5](q_c), and VP open
(its outlet, EGL(T1) − h_L3a(q) + h_L8(s), below h_set,VP(s) by STATE_MARGIN, asserted).

At q = q_L CV1 passes nothing; closing it leaves T1's side with nothing but VP's setting to fix
its pressure, so the heads across PU are not a single value. They are a segment, not a ray: with
EGL(T1) = H_R0 (CV1 open at zero flow), VP is open; raising EGL(T1) (CV1 closed, its rule holding
for EGL(T1) ≥ H_R0) raises VP's outlet, EGL(T1) − h_L3a(q_L) + h_L8(s), until it reaches
h_set,VP(s) and VP turns active. VP must still pass s (S3's only way out), and no state of a PRV
passes flow with its outlet above its setting, so EGL(T1) cannot rise further:

    H_open(q_L) = H_R0 − H_R1 + h_L1(q_L) + h_L2(q_L)
    H_top(q_L)  = h_set,VP(s) − h_L8(s) + h_L3a(q_L) − H_R1 + h_L1(q_L) + h_L2(q_L)

and only H_open ≤ H ≤ H_top holds (``SuppliedStandby.open_head``, ``top_head``). 'Lower' from
H_open would claim every head above H_top too, so the point must keep the single head H_open (the
solve's, CV1 open at zero flow) with no reason (loose-ends §2 As built: "a PRV passing an assigned
supply into the discharge's part turns active at its setting, so only a segment of heads holds,
which a one-sided bound cannot say").

SC-4: the group system curve's limit point at an FCV downstream of a station
-----------------------------------------------------------------------------

The **station** network (``station_project``): two identical pumps (curve_a, speed 1) on
identical legs between ideal tees (PG1's shape), an FCV FC on the delivery line outside the
station::

    R1 (H_R1) → L1 → T1:run_inlet;  T1:run_outlet → LA1 → PA → LA2 → T2:run_inlet
    T1:branch → LB1 → PB → LB2 → T2:branch;  T2:run_outlet → L2a → FC → L2 → R2 (H_R2)

The station is S = T1:run_inlet to D = T2:run_outlet (D21); its outside is L1, L2a, FC and L2.
FC holds q_f with a fully open loss K_FC Q|Q|/(2gA²), K_FC entered as a K (test input) whose
value is ``fluids.fittings.K_globe_valve_Crane(D1, D2)`` at L2a's bore (Crane TP-410 2009 via
fluids 1.3.1: a globe-pattern body, fully open; ``FC_K``). With the station's flow Q forced from
S to D and every link inside closed (D21; proposal pump-groups.md §3.4), the outside is one chain:

- Q < q_f: FC open, H_sys(Q) = H_sys,open(Q) = H_R2 − H_R1 + h_L1(Q) + h_L2a(Q) + h_FC(Q) +
  h_L2(Q) (``station_open_rise``);
- Q = q_f: FC passes exactly its setpoint, open (its open loss) or active with any drop at least
  that (D9), and nothing fixes the pressure between it and the station (S's side reaches R1, D's
  side only FC: the links inside are closed). So every rise H ≥ H_sys,open(q_f) holds:
  valve_at_switch with openHead = H_sys,open(q_f), openHeadBound 'lower', FC named;
- Q > q_f: every way from D back to S passes FC, which passes at most q_f that way:
  beyond_limit, limitFlow = passedFlow = q_f.

No assigned flow: no floor. The group system curve does not depend on the members (their links
are closed), so both lineups below have the same curve.

The duties (``station_duty``): a leg's EGL gain at flow q is g(q) = H₀(q) − h_LA1(q) − h_LA2(q)
(the legs are identical: g for each). With PB off (closed, the standby lineup), PA alone passes
Q_1, g(Q_1) = H_sys,open(Q_1) (brentq), FC open (Q_1 below q_f, its rule asserted). With both
running, unthrottled each would pass Q_u2/2 with g(Q_u2/2) = H_sys,open(Q_u2); Q_u2 > q_f, so
FC is active (its rule asserted, drop δ = g(q_f/2) − H_sys,open(q_f) above STATE_MARGIN), the
station passes q_f split evenly, and its rise is ΔH_2 = g(q_f/2). That duty, (q_f, ΔH_2), lies
δ above the foot of the standby lineup's vertical at q_f: the standby lineup's curve, with its
limit point, passes through the other lineup's duty (loose-ends §2 SC-4).

A **station of one pump** (``one_pump_open_duty``): ``derivations_pump_groups.fcv_line``'s chain,
R1 → L1 → PU1 → L2 → FCV1 (ideal) → L3 → R2, with FCV1 set above PU1's unthrottled flow Q_u
(H₀(Q_u) = H_sys,open(Q_u), brentq), so FCV1 is open at the duty and the duty's point gives no
vertical. Its station (S = PU1:suction, D = PU1:discharge) holds nothing but PU1, so its group
system curve is PU1's system curve (PGS5's rule), and its limit point at q_f is /system-curve's:
valve_at_switch with openHead H_sys,open(q_f) = H_R2 − H_R1 + Σ h_line(q_f), 'lower'.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar, Literal

import fluids.fittings
from scipy.optimize import brentq

from opensolve_pipe.models.components import CheckValve, Component, ControlValve
from opensolve_pipe.models.project import Project
from tests.reference import derivations as dv
from tests.reference import derivations_pump_groups as dg
from tests.reference import element_laws as el
from tests.reference.case_format import (
    assigned_flow,
    check_valve,
    control_valve,
    custom_fluid,
    flow_coefficient,
    ideal_tee,
    make_project,
    pump,
    reference_node,
    reservoir,
)
from tests.reference.derivations_pump_control import Series
from tests.reference.derivations_pumps import curve_a, solve_decreasing
from tests.reference.line import Line

FLUID_NAME, RHO, MU = dv.FLUID_A
NU = MU / RHO
"""m²/s: the custom test liquid of every case here (998 kg/m³, 1 mPa·s; a test input)."""

# --------------------------------------------------------------------------- SC-3

STANDBY_D = 0.1023
"""m: the bore of every standby-network line (a test input)."""

STANDBY_SUCTION = Line(STANDBY_D, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
STANDBY_DISCHARGE = Line(STANDBY_D, 10.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T1
STANDBY_DEMAND = Line(STANDBY_D, 10.0)  # L3 (L3a, L3b in ``held``): T1 → D1
STANDBY_FEED_IN = Line(STANDBY_D, 5.0, (("entrance_sharp", 1),))  # L4: R0 → V:inlet
STANDBY_FEED_OUT = Line(STANDBY_D, 5.0)  # L5: V:outlet → T1:branch
HELD_LINE = Line(STANDBY_D, 10.0, (("entrance_sharp", 1),))  # L6: R3 → T2:branch

STANDBY_DEMAND_FLOW = 0.021
"""m³/s: D1's demand d (a test input), the flow limit; between two flows of the default grid (0
to 1.2 × 0.04 × 1 = 0.048 m³/s, 41 points, steps of 0.0012: 0.0204 and 0.0216)."""

STANDBY_FCV_SETPOINT = 0.006
"""m³/s: V1's setpoint q_v (a test input); the floor d − q_v = 0.015 m³/s lies between the
default grid's 0.0144 and 0.0156."""

H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
H_R0 = 18.0
"""m: R0's head (elevation 15, level 3 m)."""
HELD_MARGIN = 5.0
"""m: H_R3 − H_R0 in ``held`` (R3 at elevation 20, level 3 m), which keeps CV1 closed at every
flow of the range by far more than STATE_MARGIN (asserted at each flow)."""
HELD_NODE_ELEVATION = 1.0
"""m: N3's elevation, its port's (a test input)."""
HELD_NODE_PRESSURE = 2.15e5
"""Pa (gauge): N3's pressure (a test input), H_3 = 1 + 2.15·10⁵/(998 g) = 22.97 m, 4.97 m above
H_R0."""

StandbyElement = Literal["check", "fcv"]
Holder = Literal["reservoir", "reference_node"]


@dataclass(frozen=True)
class Standby:
    """The standby network: its demand d, its standby element (CV1, or V1 at q_v), and what
    holds T1's side, if anything (``held``: R3 or N3)."""

    element: StandbyElement
    d: float = STANDBY_DEMAND_FLOW
    q_v: float = STANDBY_FCV_SETPOINT
    holder: Holder | None = None

    @property
    def held(self) -> bool:
        return self.holder is not None

    @property
    def element_id(self) -> str:
        return "CV1" if self.element == "check" else "V1"

    @property
    def holder_id(self) -> str:
        return "N3" if self.holder == "reference_node" else "R3"

    @property
    def h_r3(self) -> float:
        """H_3, the head of what holds T1's side."""
        if self.holder == "reference_node":
            return HELD_NODE_ELEVATION + HELD_NODE_PRESSURE / (RHO * dv.G)
        return H_R0 + HELD_MARGIN

    def valve(self) -> CheckValve | ControlValve:
        if self.element == "check":
            return check_valve("CV1", 1.0, "check")
        return control_valve("V1", 1.0, "fcv", self.q_v)

    def k_open(self) -> float:
        """V's fully open K at its inlet pipe's bore: K_swing_check_valve_Crane(D) for CV1 (the
        model's default, ``element_laws.default_valve_k``), 0 for the ideal V1."""
        valve = self.valve()
        return el.valve_k(valve.valve_type, valve.resistance, STANDBY_FEED_IN.d)

    def branch_loss(self, q_s: float) -> float:
        """h_L4 + h_V + h_L5 at V's flow q_s (R0 → T1), V open."""
        return (
            STANDBY_FEED_IN.head_loss(q_s, NU)
            + el.valve_loss(self.k_open(), q_s, STANDBY_FEED_IN.d)
            + STANDBY_FEED_OUT.head_loss(q_s, NU)
        )

    def project(self) -> Project:
        curve = curve_a()
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, curve.id),
            ideal_tee("T1", 1.0),
            assigned_flow("D1", 1.0, self.d),
            reservoir("R0", 15.0, 3.0),
            self.valve(),
        ]
        connections = [
            STANDBY_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            STANDBY_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            STANDBY_FEED_IN.connect("L4", "R0:port_1", f"{self.element_id}:inlet"),
            STANDBY_FEED_OUT.connect("L5", f"{self.element_id}:outlet", "T1:branch"),
        ]
        if self.held:
            holder = (
                reference_node("N3", HELD_NODE_ELEVATION, HELD_NODE_PRESSURE)
                if self.holder == "reference_node"
                else reservoir("R3", 20.0, 3.0)
            )
            components += [ideal_tee("T2", 1.0), holder]
            connections += [
                STANDBY_DEMAND.connect("L3a", "T1:run_outlet", "T2:run_inlet"),
                STANDBY_DEMAND.connect("L3b", "T2:run_outlet", "D1:port_1"),
                HELD_LINE.connect("L6", f"{self.holder_id}:port_1", "T2:branch"),
            ]
        else:
            connections.append(STANDBY_DEMAND.connect("L3", "T1:run_outlet", "D1:port_1"))
        name = f"standby-{self.element}{f'-held-{self.holder_id}' if self.held else ''}"
        return make_project(
            f"ref-{name.lower()}",
            f"A pump feeding a demand, standby behind {self.element_id}"
            + (f", {self.holder_id} on the demand line" if self.held else ""),
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[curve],
        )


def standby(element: StandbyElement) -> Standby:
    return Standby(element)


def held(holder: Holder = "reservoir") -> Standby:
    return Standby("check", holder=holder)


def pump_lines(q: float) -> float:
    """h_L1(q) + h_L2(q): the forced flow's own lines, R1 → PU → T1."""
    return STANDBY_SUCTION.head_loss(q, NU) + STANDBY_DISCHARGE.head_loss(q, NU)


def standby_head(net: Standby, q: float) -> float:
    """H_sys(q) of the standby network, V open passing q_s = d − q ≥ 0 (and, for V1, at most
    q_v): H_R0 − H_R1 + h_L1(q) + h_L2(q) − [h_L4 + h_V + h_L5](d − q)."""
    if net.held:
        raise ValueError("the held network has its own closed form (held_head)")
    q_s = net.d - q
    if q_s < 0.0 or (net.element == "fcv" and q_s > net.q_v):
        raise ValueError(f"V passes {q_s} m³/s at q {q}: outside the window it is open in")
    return H_R0 - H_R1 + pump_lines(q) - net.branch_loss(q_s)


def standby_open_head(net: Standby) -> float:
    """H_open(d) = H_R0 − H_R1 + h_L1(d) + h_L2(d): the head across PU at q = d with V open at
    zero flow (its own loss zero), the foot of the heads that hold there (openHead, 'lower')."""
    return H_R0 - H_R1 + pump_lines(net.d)


def standby_floor_head(net: Standby) -> float:
    """V1's floor, q = d − q_v: H_sys(d − q_v) with V1 fully open at q_v, the top of the heads
    that hold there (openHead, 'upper')."""
    if net.element != "fcv":
        raise ValueError("only V1 sets a floor")
    return standby_head(net, net.d - net.q_v)


def standby_valve_ports(net: Standby, q: float) -> tuple[float, float]:
    """EGL at V's inlet and outlet at a forced flow q of the window, V open: R0 − h_L4(q_s) and
    that less V's open loss."""
    q_s = net.d - q
    h_in = H_R0 - STANDBY_FEED_IN.head_loss(q_s, NU)
    return h_in, h_in - el.valve_loss(net.k_open(), q_s, STANDBY_FEED_IN.d)


def standby_open_problem(net: Standby, q: float) -> str | None:
    """None when V is open by its rules at the forced flow q inside the window (margin 0: open
    is the only state that supplies D1 there, so no margin is needed to make it unambiguous;
    near the limit CV1's open loss is far below STATE_MARGIN), and the forced flow's lines are
    turbulent at q > 0 (Crane K, design §2.3)."""
    q_s = net.d - q
    if q > 0.0:
        for line in (STANDBY_SUCTION, STANDBY_DISCHARGE):
            dv.require_regime(q, line.d, NU, "turbulent")
    h_in, h_out = standby_valve_ports(net, q)
    return el.valve_state_problem(
        net.valve(), "open", q_s, h_in, h_out, RHO, 0.0, STANDBY_FEED_IN.d, STANDBY_FEED_OUT.d
    )


def held_head(net: Standby, q: float) -> float:
    """H_sys(q) of the held network, CV1 closed (``held_closed_problem``): H_3 − H_R1 +
    h_L1(q) + h_L2(q) + h_L3a(q) − h_L6(d − q); at q = d one head, h_L6(0) = 0."""
    if not net.held:
        raise ValueError("held_head is the held network's closed form")
    return (
        net.h_r3
        - H_R1
        + pump_lines(q)
        + STANDBY_DEMAND.head_loss(q, NU)
        - HELD_LINE.head_loss(net.d - q, NU)
    )


def held_closed_problem(net: Standby, q: float) -> str | None:
    """None when CV1 is closed by its rule (no flow, the head across it, H_R0 − EGL(T1), below
    its cracking head 0 by STATE_MARGIN) at the held network's forced flow q, with EGL(T1) =
    H_3 − h_L6(d − q) + h_L3a(q)."""
    egl_t1 = net.h_r3 - HELD_LINE.head_loss(net.d - q, NU) + STANDBY_DEMAND.head_loss(q, NU)
    return el.valve_state_problem(net.valve(), "closed", 0.0, H_R0, egl_t1, RHO, el.STATE_MARGIN)


@dataclass(frozen=True)
class StandbyDuty:
    flow: float
    head: float
    egl_t1: float


def standby_duty(net: Standby) -> StandbyDuty:
    """The case's own solve of the standby network with CV1: CV1 closed, PU passing d on its
    curve at H₀(d). Raises unless CV1's rule keeps it closed by STATE_MARGIN, PU runs clearly
    below its shutoff head and the lines are turbulent."""
    if net.element != "check" or net.held:
        raise ValueError("standby_duty is the standby network with CV1")
    curve = curve_a()
    head = el.pump_head(curve, 1.0, net.d)
    egl_t1 = H_R1 - pump_lines(net.d) + head
    for line in (STANDBY_SUCTION, STANDBY_DISCHARGE, STANDBY_DEMAND):
        dv.require_regime(net.d, line.d, NU, "turbulent")
    problem = el.valve_state_problem(net.valve(), "closed", 0.0, H_R0, egl_t1, RHO, el.STATE_MARGIN)
    if problem is not None:
        raise ValueError(f"CV1 {problem}")
    pump_problem = el.pump_state_problem("on", curve, 1.0, "running", net.d, head, el.STATE_MARGIN)
    if pump_problem is not None:
        raise ValueError(f"PU {pump_problem}")
    return StandbyDuty(net.d, head, egl_t1)


# --------------------------------------------------------------------------- SC-3 at a setting

PRV_R0_HEAD = 20.0
"""m: R0's head in the PRV standby network (elevation 17, level 3 m; test inputs)."""
PRV_SETTING = 1.0e5
"""Pa (gauge): V1's setpoint in the PRV standby network (a test input): h_set(0) = 1 + 10⁵/(998
g) = 11.22 m, 8.8 m below R0's head and far below EGL(T1) in the case's solve."""

SUCTION_FEED = Line(STANDBY_D, 5.0)  # LS1: S1 → TS:run_inlet
SUCTION_SUCTION = Line(STANDBY_D, 4.0, (("elbow_90_lr", 1),))  # LS2: TS:run_outlet → PU:suction
SUCTION_DISCHARGE = Line(STANDBY_D, 20.0, (("elbow_90_lr", 1), ("exit", 1)))  # LS3: PU → R2
SUCTION_SPILL_IN = Line(STANDBY_D, 3.0)  # LS4: TS:branch → V1:inlet
SUCTION_SPILL_OUT = Line(STANDBY_D, 8.0, (("exit", 1),))  # LS5: V1:outlet → R3

SUCTION_H_R2 = 30.0
"""m: R2's head in the suction PSV network (elevation 28, level 2 m; test inputs)."""
SUCTION_H_R3 = 10.0
"""m: R3's head (elevation 8, level 2 m)."""
PSV_SETTING = 1.5e5
"""Pa (gauge): V1's setpoint in the suction PSV network (a test input): h_set(0) = 1 + 1.5·10⁵/
(998 g) = 16.33 m, between R3's 10 m and R2's 30 m."""

SUPPLY_FLOW = 0.0025
"""m³/s: S3's supply s in the supplied standby network (a test input); the limit d − s =
0.0185 m³/s lies between the default grid's 0.018 and 0.0192."""
SUPPLY_LINE_IN = Line(STANDBY_D, 5.0)  # L7: S3 → VP:inlet
SUPPLY_LINE_OUT = Line(STANDBY_D, 5.0)  # L8: VP:outlet → T2:branch
VP_SETTING = 2.0e5
"""Pa (gauge): VP's setpoint (a test input): h_set,VP(0) = 1 + 2·10⁵/(998 g) = 21.44 m, about
3.4 m above VP's outlet at the limit with CV1 open at zero flow."""


def _setting_head(valve: ControlValve, q: float, d: float) -> float:
    """h_set(Q) = z_port + p_set/(ρg) + v²/(2g) (``element_laws.setpoint_head``) at the PRV's
    outlet port or the PSV's inlet port, v on the pipe there (bore d)."""
    port = "outlet" if valve.valve_type == "prv" else "inlet"
    return el.setpoint_head(el.port_elevation(valve, port), valve.setpoint, RHO, q, d)


@dataclass(frozen=True)
class PrvStandby:
    """Network B: the standby network with an ideal PRV V1 at p_set in CV1's place, R0 at
    ``PRV_R0_HEAD`` (module docstring)."""

    d: float = STANDBY_DEMAND_FLOW
    p_set: float = PRV_SETTING

    element_id: ClassVar[str] = "V1"
    node_ids: ClassVar[tuple[str, ...]] = ("D1",)

    @property
    def limit(self) -> float:
        return self.d

    def valve(self) -> ControlValve:
        return control_valve("V1", 1.0, "prv", self.p_set)

    def project(self) -> Project:
        curve = curve_a()
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, curve.id),
            ideal_tee("T1", 1.0),
            assigned_flow("D1", 1.0, self.d),
            reservoir("R0", 17.0, 3.0),
            self.valve(),
        ]
        connections = [
            STANDBY_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            STANDBY_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            STANDBY_DEMAND.connect("L3", "T1:run_outlet", "D1:port_1"),
            STANDBY_FEED_IN.connect("L4", "R0:port_1", "V1:inlet"),
            STANDBY_FEED_OUT.connect("L5", "V1:outlet", "T1:branch"),
        ]
        return make_project(
            "ref-standby-prv",
            "A pump feeding a demand, standby behind a PRV at its setting",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[curve],
        )

    def setting_head(self, q_s: float) -> float:
        """h_set(q_s) at V1's outlet port, v on L5."""
        return _setting_head(self.valve(), q_s, STANDBY_FEED_OUT.d)

    def head(self, q: float) -> float:
        """H_sys(q) for 0 ≤ q < d, V1 active passing q_s = d − q: h_set(q_s) − h_L5(q_s) −
        H_R1 + h_L1(q) + h_L2(q)."""
        q_s = self.d - q
        if not q_s > 0.0:
            raise ValueError(f"V1 passes {q_s} m³/s at q {q}: the closed form is for q < d")
        return self.setting_head(q_s) - STANDBY_FEED_OUT.head_loss(q_s, NU) - H_R1 + pump_lines(q)

    def open_head(self) -> float:
        """H_set(d) = h_set(0) − H_R1 + h_L1(d) + h_L2(d), h_set(0) = z_V1 + p_set/(ρg): V1 at
        its setting passing no flow, the foot of the heads that hold at q = d ('lower')."""
        return self.setting_head(0.0) - H_R1 + pump_lines(self.d)

    def state_problem(self, q: float) -> str | None:
        """None when V1 is active by prvstatus (STATE_MARGIN) at the forced flow 0 ≤ q < d, its
        inlet at H_R0' − h_L4(q_s) and its outlet at h_set(q_s), and PU's lines are turbulent."""
        q_s = self.d - q
        if q > 0.0:
            for line in (STANDBY_SUCTION, STANDBY_DISCHARGE):
                dv.require_regime(q, line.d, NU, "turbulent")
        h_in = PRV_R0_HEAD - STANDBY_FEED_IN.head_loss(q_s, NU)
        return el.valve_state_problem(
            self.valve(),
            "active",
            q_s,
            h_in,
            self.setting_head(q_s),
            RHO,
            el.STATE_MARGIN,
            STANDBY_FEED_IN.d,
            STANDBY_FEED_OUT.d,
        )

    def duty(self) -> StandbyDuty:
        """The case's own solve: V1 closed, PU passing d on its curve at H₀(d). Raises unless
        prvstatus keeps V1 closed by STATE_MARGIN (its inlet at H_R0', its outlet at EGL(T1)), PU
        runs clearly below its shutoff head and the lines are turbulent."""
        curve = curve_a()
        head = el.pump_head(curve, 1.0, self.d)
        egl_t1 = H_R1 - pump_lines(self.d) + head
        for line in (STANDBY_SUCTION, STANDBY_DISCHARGE, STANDBY_DEMAND):
            dv.require_regime(self.d, line.d, NU, "turbulent")
        problem = el.valve_state_problem(
            self.valve(),
            "closed",
            0.0,
            PRV_R0_HEAD,
            egl_t1,
            RHO,
            el.STATE_MARGIN,
            STANDBY_FEED_IN.d,
            STANDBY_FEED_OUT.d,
        )
        if problem is not None:
            raise ValueError(f"V1 {problem}")
        pump_problem = el.pump_state_problem(
            "on", curve, 1.0, "running", self.d, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return StandbyDuty(self.d, head, egl_t1)


@dataclass(frozen=True)
class SuctionPsv:
    """Network P2: an assigned supply S1 feeding PU's suction, an ideal PSV V1 at p_set spilling
    the rest to R3 (module docstring)."""

    d: float = STANDBY_DEMAND_FLOW
    p_set: float = PSV_SETTING

    element_id: ClassVar[str] = "V1"
    node_ids: ClassVar[tuple[str, ...]] = ("S1",)

    @property
    def limit(self) -> float:
        return self.d

    def valve(self) -> ControlValve:
        return control_valve("V1", 1.0, "psv", self.p_set)

    def project(self) -> Project:
        curve = curve_a()
        components: list[Component] = [
            assigned_flow("S1", 0.5, -self.d),
            ideal_tee("TS", 0.5),
            pump("PU", 0.5, curve.id),
            reservoir("R2", 28.0, 2.0),
            self.valve(),
            reservoir("R3", 8.0, 2.0),
        ]
        connections = [
            SUCTION_FEED.connect("LS1", "S1:port_1", "TS:run_inlet"),
            SUCTION_SUCTION.connect("LS2", "TS:run_outlet", "PU:suction"),
            SUCTION_DISCHARGE.connect("LS3", "PU:discharge", "R2:port_1"),
            SUCTION_SPILL_IN.connect("LS4", "TS:branch", "V1:inlet"),
            SUCTION_SPILL_OUT.connect("LS5", "V1:outlet", "R3:port_1"),
        ]
        return make_project(
            "ref-suction-psv",
            "A supply feeding a pump's suction, a PSV spilling the rest",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[curve],
        )

    def setting_head(self, q_s: float) -> float:
        """h_set(q_s) at V1's inlet port, v on LS4."""
        return _setting_head(self.valve(), q_s, SUCTION_SPILL_IN.d)

    def head(self, q: float) -> float:
        """H_sys(q) for 0 ≤ q < d, V1 active passing q_s = d − q: H_R2 + h_LS3(q) + h_LS2(q) −
        h_set(q_s) − h_LS4(q_s)."""
        q_s = self.d - q
        if not q_s > 0.0:
            raise ValueError(f"V1 passes {q_s} m³/s at q {q}: the closed form is for q < d")
        return (
            SUCTION_H_R2
            + SUCTION_DISCHARGE.head_loss(q, NU)
            + SUCTION_SUCTION.head_loss(q, NU)
            - self.setting_head(q_s)
            - SUCTION_SPILL_IN.head_loss(q_s, NU)
        )

    def open_head(self) -> float:
        """H_set(d) = H_R2 − h_set(0) + h_LS2(d) + h_LS3(d), h_set(0) = z_V1 + p_set/(ρg): V1 at
        its setting passing no flow, the foot of the heads that hold at q = d ('lower')."""
        return (
            SUCTION_H_R2
            - self.setting_head(0.0)
            + SUCTION_SUCTION.head_loss(self.d, NU)
            + SUCTION_DISCHARGE.head_loss(self.d, NU)
        )

    def state_problem(self, q: float) -> str | None:
        """None when V1 is active by psvstatus (STATE_MARGIN) at the forced flow 0 ≤ q < d, its
        inlet at h_set(q_s) and its outlet at H_R3 + h_LS5(q_s), and PU's lines are turbulent."""
        q_s = self.d - q
        if q > 0.0:
            for line in (SUCTION_SUCTION, SUCTION_DISCHARGE):
                dv.require_regime(q, line.d, NU, "turbulent")
        h_out = SUCTION_H_R3 + SUCTION_SPILL_OUT.head_loss(q_s, NU)
        return el.valve_state_problem(
            self.valve(),
            "active",
            q_s,
            self.setting_head(q_s),
            h_out,
            RHO,
            el.STATE_MARGIN,
            SUCTION_SPILL_IN.d,
            SUCTION_SPILL_OUT.d,
        )


@dataclass(frozen=True)
class SuppliedStandby:
    """Network Q1: the standby network with CV1, D1's line split by T2, and an assigned supply S3
    feeding T2 through an ideal PRV VP (module docstring)."""

    d: float = STANDBY_DEMAND_FLOW
    s: float = SUPPLY_FLOW
    p_vp: float = VP_SETTING

    element_id: ClassVar[str] = "CV1"
    node_ids: ClassVar[tuple[str, ...]] = ("D1", "S3")

    @property
    def limit(self) -> float:
        """q_L = d − s."""
        return self.d - self.s

    def valve(self) -> CheckValve:
        return check_valve("CV1", 1.0, "check")

    def vp(self) -> ControlValve:
        return control_valve("VP", 1.0, "prv", self.p_vp)

    def project(self) -> Project:
        curve = curve_a()
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, curve.id),
            ideal_tee("T1", 1.0),
            ideal_tee("T2", 1.0),
            assigned_flow("D1", 1.0, self.d),
            reservoir("R0", 15.0, 3.0),
            self.valve(),
            assigned_flow("S3", 1.0, -self.s),
            self.vp(),
        ]
        connections = [
            STANDBY_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            STANDBY_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            STANDBY_DEMAND.connect("L3a", "T1:run_outlet", "T2:run_inlet"),
            STANDBY_DEMAND.connect("L3b", "T2:run_outlet", "D1:port_1"),
            STANDBY_FEED_IN.connect("L4", "R0:port_1", "CV1:inlet"),
            STANDBY_FEED_OUT.connect("L5", "CV1:outlet", "T1:branch"),
            SUPPLY_LINE_IN.connect("L7", "S3:port_1", "VP:inlet"),
            SUPPLY_LINE_OUT.connect("L8", "VP:outlet", "T2:branch"),
        ]
        return make_project(
            "ref-standby-supplied",
            "A pump feeding a demand, standby behind CV1, a supply through a PRV into the demand",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[curve],
        )

    def egl_t1(self, q: float) -> float:
        """EGL(T1) at a forced flow 0 ≤ q ≤ q_L, CV1 open passing q_c = d − s − q (at q_L: open
        at zero flow, H_R0)."""
        q_c = self.limit - q
        if q_c < 0.0:
            raise ValueError(f"CV1 passes {q_c} m³/s at q {q}: the closed form is for q ≤ q_L")
        return H_R0 - Standby("check").branch_loss(q_c)

    def head(self, q: float) -> float:
        """H_sys(q) for 0 ≤ q ≤ q_L, CV1 open: H_R0 − H_R1 + h_L1(q) + h_L2(q) − [h_L4 + h_CV +
        h_L5](d − s − q); at q_L the solve's head, H_open(q_L)."""
        return self.egl_t1(q) - H_R1 + pump_lines(q)

    def open_head(self) -> float:
        """H_open(q_L) = H_R0 − H_R1 + h_L1(q_L) + h_L2(q_L): CV1 open at zero flow, the foot of
        the segment of heads that hold at q_L."""
        return H_R0 - H_R1 + pump_lines(self.limit)

    def vp_setting_head(self) -> float:
        """h_set,VP(s) at VP's outlet port, v on L8."""
        return _setting_head(self.vp(), self.s, SUPPLY_LINE_OUT.d)

    def top_head(self) -> float:
        """H_top(q_L) = h_set,VP(s) − h_L8(s) + h_L3a(q_L) − H_R1 + h_L1(q_L) + h_L2(q_L): the
        top of the segment, VP active at its setting, EGL(T1) as high as it can stand."""
        egl_t1 = (
            self.vp_setting_head()
            - SUPPLY_LINE_OUT.head_loss(self.s, NU)
            + STANDBY_DEMAND.head_loss(self.limit, NU)
        )
        return egl_t1 - H_R1 + pump_lines(self.limit)

    def vp_outlet(self, q: float) -> float:
        """EGL(VP:outlet) = EGL(T1) − h_L3a(q) + h_L8(s), CV1 open (``egl_t1``)."""
        return (
            self.egl_t1(q) - STANDBY_DEMAND.head_loss(q, NU) + SUPPLY_LINE_OUT.head_loss(self.s, NU)
        )

    def state_problem(self, q: float) -> str | None:
        """None when, at the forced flow 0 ≤ q ≤ q_L, VP is open by prvstatus (its outlet below
        h_set,VP(s) by STATE_MARGIN; ideal, so its inlet equals its outlet) and, for q < q_L, CV1
        is open by its rule (margin 0, the only state that supplies D1 there), and PU's and the
        supply's lines are turbulent."""
        if q > 0.0:
            for line in (STANDBY_SUCTION, STANDBY_DISCHARGE):
                dv.require_regime(q, line.d, NU, "turbulent")
        for line in (SUPPLY_LINE_IN, SUPPLY_LINE_OUT):
            dv.require_regime(self.s, line.d, NU, "turbulent")
        h_out = self.vp_outlet(q)
        problem = el.valve_state_problem(
            self.vp(),
            "open",
            self.s,
            h_out,
            h_out,
            RHO,
            el.STATE_MARGIN,
            SUPPLY_LINE_IN.d,
            SUPPLY_LINE_OUT.d,
        )
        if problem is not None:
            return f"VP {problem}"
        q_c = self.limit - q
        if q_c == 0.0:
            return None
        cv = Standby("check")
        h_in = H_R0 - STANDBY_FEED_IN.head_loss(q_c, NU)
        h_cv_out = h_in - el.valve_loss(cv.k_open(), q_c, STANDBY_FEED_IN.d)
        problem = el.valve_state_problem(self.valve(), "open", q_c, h_in, h_cv_out, RHO, 0.0)
        return None if problem is None else f"CV1 {problem}"


# --------------------------------------------------------------------------- SC-4

STATION_INLET = Line(0.2027, 10.0, (("entrance_sharp", 1),))  # L1: R1 → T1:run_inlet
STATION_LEG_SUCTION = Line(0.1023, 4.0, (("elbow_90_lr", 1),))  # LA1, LB1
STATION_LEG_DISCHARGE = Line(0.1023, 6.0, (("gate_valve", 1),))  # LA2, LB2
STATION_LEAD = Line(0.1541, 5.0)  # L2a: T2:run_outlet → FC:inlet
STATION_OUTLET = Line(0.1541, 120.0, (("elbow_90_lr", 2), ("exit", 1)))  # L2: FC → R2

STATION_H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
STATION_H_R2 = 22.0
"""m: R2's head (elevation 20, level 2 m)."""

STATION_SETPOINT = 0.045
"""m³/s: FC's setpoint q_f (a test input): above the standby lineup's duty Q_1 and below both
pumps' unthrottled flow Q_u2 (asserted in ``station_duty``)."""

FC_K = float(fluids.fittings.K_globe_valve_Crane(D1=STATION_LEAD.d, D2=STATION_LEAD.d))
"""FC's fully open K at its inlet pipe's bore: ``fluids.fittings.K_globe_valve_Crane(D1, D2)``
with D1 = D2 = L2a's bore (Crane TP-410 2009 via fluids 1.3.1), entered as the valve's K."""

StationLineup = Literal["standby", "both"]


def station_fcv(setpoint: float = STATION_SETPOINT) -> ControlValve:
    """FC: an FCV at ``setpoint`` m³/s whose fully open K is ``FC_K``, entered as a K."""
    return control_valve("FC", 1.0, "fcv", setpoint, resistance=flow_coefficient("K", FC_K))


def station_project(lineup: StationLineup, setpoint: float = STATION_SETPOINT) -> Project:
    """The station network; lineup 'standby' has PB off (closed), 'both' both pumps running."""
    curve = curve_a()
    components: list[Component] = [
        reservoir("R1", 0.0, 3.0),
        ideal_tee("T1", 0.5),
        pump("PA", 0.5, curve.id),
        pump("PB", 0.5, curve.id, status="off" if lineup == "standby" else "on"),
        ideal_tee("T2", 1.0),
        station_fcv(setpoint),
        reservoir("R2", 20.0, 2.0),
    ]
    connections = [
        STATION_INLET.connect("L1", "R1:port_1", "T1:run_inlet"),
        STATION_LEG_SUCTION.connect("LA1", "T1:run_outlet", "PA:suction"),
        STATION_LEG_DISCHARGE.connect("LA2", "PA:discharge", "T2:run_inlet"),
        STATION_LEG_SUCTION.connect("LB1", "T1:branch", "PB:suction"),
        STATION_LEG_DISCHARGE.connect("LB2", "PB:discharge", "T2:branch"),
        STATION_LEAD.connect("L2a", "T2:run_outlet", "FC:inlet"),
        STATION_OUTLET.connect("L2", "FC:outlet", "R2:port_1"),
    ]
    return make_project(
        f"ref-station-fcv-{lineup}",
        "Two identical pumps, an FCV on the delivery line"
        + (", PB on standby" if lineup == "standby" else ""),
        custom_fluid(FLUID_NAME, RHO, MU),
        components,
        connections,
        pump_library=[curve],
    )


def fc_open_loss(q: float) -> float:
    """FC's fully open loss K_FC Q|Q|/(2gA²) at L2a's bore (``element_laws.valve_loss``)."""
    return el.valve_loss(FC_K, q, STATION_LEAD.d)


def station_open_rise(q: float) -> float:
    """H_sys,open(Q) = H_R2 − H_R1 + h_L1(Q) + h_L2a(Q) + h_FC,open(Q) + h_L2(Q): the rise the
    outside needs at a station flow Q with FC fully open."""
    return (
        STATION_H_R2
        - STATION_H_R1
        + STATION_INLET.head_loss(q, NU)
        + STATION_LEAD.head_loss(q, NU)
        + fc_open_loss(q)
        + STATION_OUTLET.head_loss(q, NU)
    )


def leg_gain(q: float) -> float:
    """g(q) = H₀(q) − h_LA1(q) − h_LA2(q): a running leg's EGL gain, T1 → T2, at flow q."""
    return (
        el.pump_head(curve_a(), 1.0, q)
        - STATION_LEG_SUCTION.head_loss(q, NU)
        - STATION_LEG_DISCHARGE.head_loss(q, NU)
    )


def fc_ports(q: float, rise: float) -> tuple[float, float]:
    """EGL at FC's inlet and outlet at a station flow q with the station adding ``rise``."""
    h_in = STATION_H_R1 - STATION_INLET.head_loss(q, NU) + rise - STATION_LEAD.head_loss(q, NU)
    return h_in, STATION_H_R2 + STATION_OUTLET.head_loss(q, NU)


def station_open_problem(q: float, setpoint: float = STATION_SETPOINT) -> str | None:
    """None when FC is open by its rule (EPANET 2.2 fcvstatus: below its setpoint, by more than
    0.1 %, with a drop of at least 0, here its open loss) at a station flow 0 < q < q_f with the
    outside's rise H_sys,open(q), and the outside's lines are turbulent (Crane K, design §2.3)."""
    for line in (STATION_INLET, STATION_LEAD, STATION_OUTLET):
        dv.require_regime(q, line.d, NU, "turbulent")
    h_in, h_out = fc_ports(q, station_open_rise(q))
    return el.valve_state_problem(
        station_fcv(setpoint),
        "open",
        q,
        h_in,
        h_out,
        RHO,
        el.STATE_MARGIN,
        STATION_LEAD.d,
        STATION_OUTLET.d,
    )


def _root(fn: Callable[[float], float], low: float, high: float) -> float:
    return float(brentq(fn, low, high, xtol=1.0e-15, rtol=1.0e-15, maxiter=200))


@dataclass(frozen=True)
class StationDuty:
    """The case's own solve: the station's flow and rise, FC's state, each pump's flow."""

    flow: float
    rise: float
    fc_state: Literal["open", "active"]
    pump_flows: dict[str, float]


def station_duty(lineup: StationLineup, setpoint: float = STATION_SETPOINT) -> StationDuty:
    """The duty of each lineup (module docstring), every state checked by its rule with
    STATE_MARGIN and every line turbulent; raises unless the standby lineup's flow lies clearly
    below q_f (FC open) and both pumps' unthrottled flow clearly above it (FC active)."""
    curve = curve_a()
    fc = station_fcv(setpoint)
    d_in, d_out = STATION_LEAD.d, STATION_OUTLET.d
    state: Literal["open", "active"]
    if lineup == "standby":
        q1 = _root(lambda q: leg_gain(q) - station_open_rise(q), 1.0e-6, 0.1)
        if not q1 < 0.95 * setpoint:
            raise ValueError(f"the standby duty {q1} must lie clearly below q_f {setpoint}")
        problem = el.valve_state_problem(
            fc, "open", q1, *fc_ports(q1, leg_gain(q1)), RHO, el.STATE_MARGIN, d_in, d_out
        )
        if problem is not None:
            raise ValueError(f"FC {problem}")
        flows, rise, state = {"PA": q1, "PB": 0.0}, leg_gain(q1), "open"
    else:
        q_u2 = _root(lambda q: leg_gain(q / 2.0) - station_open_rise(q), 1.0e-6, 0.2)
        if not setpoint < 0.95 * q_u2:
            raise ValueError(f"q_f {setpoint} must lie clearly below the unthrottled {q_u2}")
        rise = leg_gain(setpoint / 2.0)
        problem = el.valve_state_problem(
            fc, "active", setpoint, *fc_ports(setpoint, rise), RHO, el.STATE_MARGIN, d_in, d_out
        )
        if problem is not None:
            raise ValueError(f"FC {problem}")
        flows, state = {"PA": setpoint / 2.0, "PB": setpoint / 2.0}, "active"
    q = sum(flows.values())
    for pid, qp in flows.items():
        if qp == 0.0:
            continue
        lift = el.pump_head(curve, 1.0, qp)
        problem = el.pump_state_problem("on", curve, 1.0, "running", qp, lift, el.STATE_MARGIN)
        if problem is not None:
            raise ValueError(f"{pid} {problem}")
        for line in (STATION_LEG_SUCTION, STATION_LEG_DISCHARGE):
            dv.require_regime(qp, line.d, NU, "turbulent")
    for line in (STATION_INLET, STATION_LEAD, STATION_OUTLET):
        dv.require_regime(q, line.d, NU, "turbulent")
    return StationDuty(q, rise, state, flows)


ONE_PUMP_SETPOINT = 0.0366
"""m³/s: FCV1's setpoint in the station of one pump (a test input): above PU1's unthrottled flow
Q_u (asserted, by 5 %) and between the default grid's flows 0.036 and 0.0372 (0 to 0.048 m³/s,
41 points)."""


def one_pump_open_duty(setpoint: float = ONE_PUMP_SETPOINT) -> tuple[Series, float]:
    """``dg.fcv_line(setpoint)`` and its duty's flow Q_u, PU1 unthrottled: H₀(Q_u) =
    H_sys,open(Q_u) (brentq). Raises unless Q_u lies clearly below the setpoint, FCV1 is open by
    its rule there (fcvstatus: below its setpoint by more than 0.1 %, no drop: ideal) and the
    lines are turbulent."""
    chain = dg.fcv_line(setpoint)
    curve = curve_a()
    q_u = solve_decreasing(lambda q: el.pump_head(curve, 1.0, q) - dg.fcv_line_open_rise(chain, q))
    if not q_u < 0.95 * setpoint:
        raise ValueError(f"the duty {q_u} must lie clearly below the setpoint {setpoint}")
    fcv1 = chain.elements[1]
    assert isinstance(fcv1, ControlValve)
    h_in, h_out = dg.fcv_line_valve_ports(chain, q_u, dg.fcv_line_open_rise(chain, q_u))
    problem = el.valve_state_problem(
        fcv1, "open", q_u, h_in, h_out, RHO, el.STATE_MARGIN, chain.lines[1].d, chain.lines[2].d
    )
    if problem is not None:
        raise ValueError(f"FCV1 {problem}")
    for line in chain.lines:
        dv.require_regime(q_u, line.d, NU, "turbulent")
    return chain, q_u
