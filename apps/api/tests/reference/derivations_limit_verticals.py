"""Closed forms for two limit points of slice B-engine (docs/proposals/solver-limits.md §6.1:
B2-3's foot check with a standby pump and its discharge check, B2-5's network Q3; CLAUDE.md D4,
D6, D9, D10): a system curve's point at its flow limit where the whole standby path across the
cut passes no flow and every head from the foot up holds (a true vertical, 'lower'), and a point
at an FCV's switch where a PRV that moves with the freed pressure bounds the heads that hold to a
segment (one head, no vertical).

Written from the proposal, D10, D9, TSD §5.6, the models (``models/api.py``) and the existing
reference tests by a tester who did not read ``services/``; nothing here imports
``opensolve_pipe.services``. The laws are the suite's own: ``line.Line`` (Darcy–Weisbach, f from
``fluids.friction.Colebrook`` (Colebrook 1939, the closed-form Lambert-W solution, design §2.1),
the fitting K from the ``fluids.fittings`` functions ``line.FITTING_SOURCES`` names);
``element_laws.pump_head`` (the PCHIP curve with the affinity laws, design §2.2);
``element_laws.valve_k`` (a swing check valve's K is
``fluids.fittings.K_swing_check_valve_Crane(D)``, Crane TP-410 2009 via fluids 1.3.1, at its
inlet pipe's bore; an FCV or PRV without a resistance is ideal, K = 0 fully open);
``element_laws.setpoint_head`` (a PRV's setting head h_set(Q) = z + p_set/(ρg) + v(Q)²/(2g) at its
outlet port, the setpoint gauge static pressure, CLAUDE.md D4);
``element_laws.valve_state_problem`` and ``pump_state_problem`` (the status rules of design §5,
EPANET 2.2 cvstatus, fcvstatus, prvstatus and pumpstatus in EGL form, CLAUDE.md D9). Ideal tees
hold one EGL at their three ports (lossModel 'ideal'). Every pipe, elevation, level, curve point,
flow and setpoint is a test input. g is ``fluids.constants.g`` (``derivations.G``).

The foot check: a standby path of a foot check, a standby pump and its discharge check
-------------------------------------------------------------------------------------------

The **foot-check standby** network (``FootCheckStandby``; the roadmap's "a foot check, a standby
pump and its discharge check", one of B2-3's five layouts)::

    R1 (H_R1) → L1 → PU (curve_a) → L2 → T1:run_inlet            T1 an ideal tee
    T1:run_outlet → L3 → D1 (assigned flow, demand d)
    R0 (H_R0) → L4 → FC → L5 → PS (curve_b, on) → L6 → CV2 → L7 → T1:branch

FC (the foot check) and CV2 (the standby's discharge check) are swing check valves with cracking
pressure 0; PS is a fixed-speed pump on ``curve_b`` at speed 1, so its shutoff head is
s²H₀(0) = 30 m, ``curve_b``'s first point (Q = 0, 30 m: a test input; PCHIP passes through its
points). With PU replaced by a forced flow q (CLAUDE.md D10), continuity at T1 with D1 withdrawing
d (TSD §4.8) gives the standby path's flow, R0 → T1, as q_s = d − q. Write

    r(q_s) = H_b(q_s) − [h_L4 + h_FC + h_L5 + h_L6 + h_CV2 + h_L7](q_s)

for the standby path's EGL gain R0 → T1 at a forward flow q_s ≥ 0, with h_FC, h_CV2 =
K_cv q_s|q_s|/(2gA²) (``element_laws.valve_loss``) and H_b PS's curve. Then:

- 0 ≤ q < d: q_s > 0 passes FC open, PS running on its curve and CV2 open, the only states that
  pass forward flow (PS runs: its lift H_b(q_s) lies below its shutoff head, ``curve_b`` falling
  from 30 m and PCHIP keeping it monotone), so EGL(T1) = H_R0 + r(q_s) and

      H_sys(q) = H_R0 + r(d − q) − H_R1 + h_L1(q) + h_L2(q)          (``FootCheckStandby.head``)

  D1's line L3 carries d whatever q is and fixes no head. H_sys rises with q (q_s falls, so H_b
  rises and the standby's losses fall; PU's own lines lose more), towards the foot below.
- q = d (the flow limit): q_s = 0, so no line of the standby path loses anything, and every
  element on it passes no flow. Name the pockets' EGLs P1 (L5, between FC and PS) and P2 (L6,
  between PS and CV2). The rules at zero flow allow:
  FC open (P1 = H_R0) or closed (H_R0 − P1 < 0, below its cracking head): P1 ≥ H_R0;
  PS open at zero flow on its curve (P2 − P1 = s²H₀(0)) or held at no flow, its lift above its
  shutoff head (P2 − P1 > s²H₀(0); D9, CS-2): P2 ≥ P1 + s²H₀(0);
  CV2 open (EGL(T1) = P2) or closed (P2 − EGL(T1) < 0): EGL(T1) ≥ P2.
  So EGL(T1) ≥ H_R0 + s²H₀(0) in every state, and each EGL(T1) at or above it holds: P1 = H_R0,
  P2 = H_R0 + s²H₀(0), CV2 open at the bound and closed above it, which leaves T1's side (T1, L2,
  L3, D1 and PU's discharge) with nothing fixing its pressure (D1 an assigned flow, never a fixed
  head, SDD §4.11; PU the forced flow). The heads across PU that hold at q = d are therefore the
  ray

      H ≥ H_foot = H_R0 + s²H₀(0) − H_R1 + h_L1(d) + h_L2(d)       (``FootCheckStandby.open_head``)

  = 30 m + h_L1(d) + h_L2(d) here (H_R0 = H_R1 = 3 m), with h_L1, h_L2 by Darcy–Weisbach with
  fluids' Colebrook and the fittings' Crane K. Below H_foot the standby would pass forward flow
  into T1, more than D1 takes with PU forced to d: no steady state. That is a true one-sided
  vertical: valve_at_switch with openHead H_foot and openHeadBound 'lower', naming the cut's
  element open at zero flow (D10; the published description of ``SystemCurvePoint.reason``).
  H_sys(q) → H_foot as q → d from below (r(q_s) → H_b(0) = s²H₀(0)), so the vertical stands on the
  curve's end.
- q > d: the standby path would pass d − q < 0, reverse, through two check valves and a pump:
  beyond_limit (the 1.6.2 rule, unchanged), naming the cut and D1, limitFlow d, passedFlow 0.
- No floor: the standby passes any forward flow.

The case's own solve (``FootCheckStandby.duty``): PU on ``curve_a`` passing d alone puts EGL(T1)
= H_R1 − h_L1(d) + H_a(d) − h_L2(d) more than STATE_MARGIN above H_R0 + s²H₀(0), so the standby
passes nothing and PU runs at (d, H_a(d)), on the vertical: at any PU flow below d the standby
would need EGL(T1) below that bound, a head across PU below H_foot, which PU's curve exceeds.

The pins (``pin_curve``; proposal §6.1: "each new vertical is pinned by a /solve on a steep curve
1 m below its foot (does not hold) and 100 m above (holds)"): PU on a straight curve through
(d, H_t), H_PU(Q) = H_t + b·(d − Q), b = 2·``PIN_DROP``/d, given by four collinear points (equal
secants, so PCHIP's interior slopes, their weighted harmonic means, and its three-point end
slopes all equal the common secant: the law is that line exactly).

- H_t ≥ H_foot: (d, H_t) is a steady state, and the only one (below d, H_PU(Q) > H_t ≥ H_foot >
  H_sys(Q); above d none), so the solve gives PU at d with head H_t.
- H_t < H_foot: no state at d. H_PU falls and H_sys rises with Q, so they cross once, at the
  root Q* of H_t + b·(d − Q) = H_sys(Q) in (0, d) (brentq, ``FootCheckStandby.pin_flow``), the
  standby passing d − Q* > 0. The pin at H_foot − 1 m lands about 4 % below d, far outside D6.

Q3: an FCV at its switch, with a PRV that bounds the move
--------------------------------------------------------

The **Q3** network (``SegmentAtSwitch``; the layout of the design's network Q3, proposal §6.1
B2-5: "the switch claim never asks whether the freed pressure can move")::

    R1 (H_R1) → L1 → PU (curve_b) → L2 → T1:run_inlet            T1 an ideal tee
    T1:run_outlet → L3 → VF → L4 → R2 (H_R2)                     VF an ideal FCV at q_f
    S3 (assigned flow, supply s) → L5 → VP → L6 → T1:branch      VP an ideal PRV at p_VP

With PU forced to q, continuity at T1 gives VF's flow q + s (L2 brings q, L6 brings s: VP is
S3's only way out), so the flow limit is q_L = q_f − s (VF passes at most q_f; S3 the assigned
flow the bound counts).

- 0 ≤ q < q_L: VF open (q + s below its setpoint; ideal, no loss), VP open (its outlet below its
  setting, asserted with STATE_MARGIN):

      EGL(T1) = H_R2 + h_L3(q + s) + h_L4(q + s)
      H_sys(q) = EGL(T1) + h_L2(q) + h_L1(q) − H_R1                    (``SegmentAtSwitch.head``)

- q = q_L: VF passes exactly q_f, fully open (drop δ = 0) or active with any drop δ ≥ 0
  (fcvstatus, D9), so EGL(T1) = H_R2 + h_L3(q_f) + h_L4(q_f) + δ. But VP must still pass s, and
  no PRV state passes flow with its outlet above its setting h_set,VP(s) = z_VP + p_VP/(ρg) +
  v_L6(s)²/(2g) (open needs the outlet at or below it, active holds it there), so EGL(T1) +
  h_L6(s) ≤ h_set,VP(s). The heads across PU that hold at q_L are the segment

      H_open = H_R2 + h_L3(q_f) + h_L4(q_f) + h_L2(q_L) + h_L1(q_L) − H_R1   (``open_head``)
      H_top  = h_set,VP(s) − h_L6(s) + h_L2(q_L) + h_L1(q_L) − H_R1          (``top_head``)

  H_open ≤ H ≤ H_top, 7.32 m tall here. Above H_top, VP would close and S3 would have no way out:
  no steady state. A 'lower' vertical from H_open would claim every head above H_top too, so the
  point keeps one head: H_open, the held state's (VF held open at its setpoint, B2-5: "where it
  refuses at a held-open FCV, ``_held_open_switch`` returns the held state's head"), with no
  reason and none of the why-fields. H_sys(q) → H_open as q → q_L from below.
- q > q_L: VF would pass more than q_f: beyond_limit, VF and S3 named, limitFlow q_L, passedFlow
  q_f (the 1.6.2 rule, unchanged). No floor: S3's supply enters the discharge's side.

The case's own solve (``SegmentAtSwitch.duty``): PU on ``curve_b`` at q_L gives H_b(q_L), inside
the segment by more than STATE_MARGIN at each end, so VF is active with drop H_b(q_L) − H_open,
VP open, and PU runs at (q_L, H_b(q_L)) (below q_L, H_sys < H_open < H_b; above, none): a
steady state at a head above the point's one head, the segment's evidence (proposal §6.1: "a
duty that holds above the kept head is evidence of a segment, not of a disagreement").

The pins (the same straight curves): at H_t inside the segment the only steady state is (q_L,
H_t), VF active with δ = H_t − H_open, VP open with its outlet H_top − H_t below its setting; at
H_t above H_top there is none at any flow (below q_L, H_PU(Q) > H_t > H_open > H_sys(Q); at q_L
the head lies above the segment; above q_L none), so the solve cannot converge; at H_t below
H_open the solve lands below q_L at the root Q* of H_t + b·(q_L − Q) = H_sys(Q), VF open.
"""

from dataclasses import dataclass
from typing import ClassVar, Literal

from scipy.optimize import brentq

from opensolve_pipe.models.components import CheckValve, Component, ControlValve, Pump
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
from tests.reference.derivations_pumps import curve_a, curve_b
from tests.reference.line import Line

FLUID_NAME, RHO, MU = dv.FLUID_A
NU = MU / RHO
"""m²/s: the custom test liquid of every case here (998 kg/m³, 1 mPa·s; a test input)."""

BORE = 0.1023
"""m: the bore of every line here (a test input)."""

Order = Literal["as listed", "reversed"]
"""The order of the project's components and connections: as listed below, or reversed (a
result must not depend on it; proposal §6.1 B2-4)."""

PIN_DROP = 10.0
"""m: a pin curve's fall over half the pinned flow (a test input): b = 2·PIN_DROP/q."""


def pin_curve(flow: float, head: float) -> PumpCurve:
    """A straight pump curve through (flow, head), H(Q) = head + b·(flow − Q), b = 2·PIN_DROP/flow
    (test input): four collinear points, so PCHIP's law is the line itself (module docstring)."""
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


def _ordered(
    order: Order, components: list[Component], connections: list[PipeConnection]
) -> tuple[list[Component], list[PipeConnection]]:
    if order == "reversed":
        return components[::-1], connections[::-1]
    return components, connections


# --------------------------------------------------------------------------- the foot check

FOOT_SUCTION = Line(BORE, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
FOOT_DISCHARGE = Line(BORE, 10.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T1:run_inlet
FOOT_DEMAND = Line(BORE, 10.0)  # L3: T1:run_outlet → D1
FOOT_INTAKE = Line(BORE, 2.0, (("entrance_sharp", 1),))  # L4: R0 → FC:inlet
FOOT_POCKET = Line(BORE, 3.0)  # L5: FC:outlet → PS:suction
STANDBY_POCKET = Line(BORE, 3.0)  # L6: PS:discharge → CV2:inlet
STANDBY_FEED = Line(BORE, 5.0)  # L7: CV2:outlet → T1:branch
STANDBY_LINES = (FOOT_INTAKE, FOOT_POCKET, STANDBY_POCKET, STANDBY_FEED)

FOOT_H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
FOOT_H_R0 = 3.0
"""m: R0's head, the standby's own intake on the same sump level (elevation 0, level 3 m)."""
FOOT_DEMAND_FLOW = 0.021
"""m³/s: D1's demand d (a test input), the flow limit; between two flows of the default grid (0
to 1.2 × 0.04 × 1 = 0.048 m³/s, 41 points, steps of 0.0012: 0.0204 and 0.0216)."""


@dataclass(frozen=True)
class FootCheckStandby:
    """The foot-check standby network (module docstring)."""

    d: float = FOOT_DEMAND_FLOW

    standby_ids: ClassVar[tuple[str, ...]] = ("FC", "PS", "CV2")
    node_ids: ClassVar[tuple[str, ...]] = ("D1",)

    @property
    def limit(self) -> float:
        return self.d

    @staticmethod
    def foot_check() -> CheckValve:
        return check_valve("FC", 0.0, "check")

    @staticmethod
    def discharge_check() -> CheckValve:
        return check_valve("CV2", 1.0, "check")

    @staticmethod
    def standby_pump() -> Pump:
        return pump("PS", 0.5, curve_b().id)

    def project(self, duty_curve: PumpCurve | None = None, order: Order = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_a`` by default: it sets the default
        range, 0 to 0.048 m³/s), its components and connections in ``order``."""
        duty = curve_a() if duty_curve is None else duty_curve
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, duty.id),
            ideal_tee("T1", 1.0),
            assigned_flow("D1", 1.0, self.d),
            reservoir("R0", 0.0, 3.0),
            self.foot_check(),
            self.standby_pump(),
            self.discharge_check(),
        ]
        connections = [
            FOOT_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            FOOT_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            FOOT_DEMAND.connect("L3", "T1:run_outlet", "D1:port_1"),
            FOOT_INTAKE.connect("L4", "R0:port_1", "FC:inlet"),
            FOOT_POCKET.connect("L5", "FC:outlet", "PS:suction"),
            STANDBY_POCKET.connect("L6", "PS:discharge", "CV2:inlet"),
            STANDBY_FEED.connect("L7", "CV2:outlet", "T1:branch"),
        ]
        components, connections = _ordered(order, components, connections)
        return make_project(
            f"ref-foot-check-standby-{order.replace(' ', '-')}",
            "A pump feeding a demand; a standby pump behind a foot check and a discharge check",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[duty, curve_b()],
        )

    @staticmethod
    def check_k() -> float:
        """K of FC and CV2 at their inlet pipes' bore: ``K_swing_check_valve_Crane(D)`` (the
        model's default, ``element_laws.valve_k``)."""
        return el.valve_k("check", None, BORE)

    @staticmethod
    def shutoff() -> float:
        """PS's shutoff head s²H₀(0) = 30 m (``curve_b``'s point at Q = 0, speed 1)."""
        return el.shutoff_head(curve_b(), 1.0)

    def standby_gain(self, q_s: float) -> float:
        """r(q_s) = H_b(q_s) − [h_L4 + h_FC + h_L5 + h_L6 + h_CV2 + h_L7](q_s): the standby
        path's EGL gain R0 → T1 at a forward flow q_s ≥ 0, every element on it passing q_s."""
        if q_s < 0.0:
            raise ValueError(f"the standby path passes no reverse flow (q_s {q_s})")
        valves = 2.0 * el.valve_loss(self.check_k(), q_s, BORE)
        lines = sum(line.head_loss(q_s, NU) for line in STANDBY_LINES)
        return el.pump_head(curve_b(), 1.0, q_s) - valves - lines

    @staticmethod
    def pump_lines(q: float) -> float:
        """h_L1(q) + h_L2(q): the forced flow's own lines, R1 → PU → T1."""
        return FOOT_SUCTION.head_loss(q, NU) + FOOT_DISCHARGE.head_loss(q, NU)

    def head(self, q: float) -> float:
        """H_sys(q) = H_R0 + r(d − q) − H_R1 + h_L1(q) + h_L2(q) for 0 ≤ q < d."""
        q_s = self.d - q
        if not q_s > 0.0:
            raise ValueError(f"the standby passes {q_s} m³/s at q {q}: the form is for q < d")
        return FOOT_H_R0 + self.standby_gain(q_s) - FOOT_H_R1 + self.pump_lines(q)

    def open_head(self) -> float:
        """H_foot = H_R0 + s²H₀(0) − H_R1 + h_L1(d) + h_L2(d): the foot of the heads that hold at
        q = d, every element of the standby path open at zero flow ('lower')."""
        return FOOT_H_R0 + self.shutoff() - FOOT_H_R1 + self.pump_lines(self.d)

    def state_problem(self, q: float) -> str | None:
        """None when, at the forced flow 0 ≤ q < d, FC and CV2 are open and PS running by their
        rules (margin 0: those are the only states that pass the standby's forward flow, which
        continuity needs, so no margin is needed to make them unambiguous; near the limit the
        valves' own losses and PS's fall below its shutoff head are far below STATE_MARGIN), and
        every line carrying flow is turbulent (Crane K, design §2.3)."""
        q_s = self.d - q
        for line in STANDBY_LINES:
            dv.require_regime(q_s, line.d, NU, "turbulent")
        if q > 0.0:
            for line in (FOOT_SUCTION, FOOT_DISCHARGE):
                dv.require_regime(q, line.d, NU, "turbulent")
        loss = el.valve_loss(self.check_k(), q_s, BORE)
        problems = [
            el.valve_state_problem(self.foot_check(), "open", q_s, loss, 0.0, RHO, 0.0),
            el.valve_state_problem(self.discharge_check(), "open", q_s, loss, 0.0, RHO, 0.0),
            el.pump_state_problem(
                "on", curve_b(), 1.0, "running", q_s, el.pump_head(curve_b(), 1.0, q_s), 0.0
            ),
        ]
        named = [f"{n} {p}" for n, p in zip(self.standby_ids, problems, strict=True) if p]
        return "; ".join(named) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_a``: (d, H_a(d)). Raises unless EGL(T1) = H_R1 −
        h_L1(d) + H_a(d) − h_L2(d) lies STATE_MARGIN above the standby's bound H_R0 + s²H₀(0)
        (so the standby passes nothing), PU runs clearly below its shutoff head and PU's lines
        are turbulent."""
        head = el.pump_head(curve_a(), 1.0, self.d)
        egl_t1 = FOOT_H_R1 - self.pump_lines(self.d) + head
        if egl_t1 - (FOOT_H_R0 + self.shutoff()) < el.STATE_MARGIN:
            raise ValueError(f"EGL(T1) {egl_t1} m does not keep the standby closed")
        for line in (FOOT_SUCTION, FOOT_DISCHARGE, FOOT_DEMAND):
            dv.require_regime(self.d, line.d, NU, "turbulent")
        problem = el.pump_state_problem(
            "on", curve_a(), 1.0, "running", self.d, head, el.STATE_MARGIN
        )
        if problem is not None:
            raise ValueError(f"PU {problem}")
        return self.d, head

    def pin_flow(self, pinned: float) -> float:
        """The forced-flow root Q* in (0, d) of H_t + b·(d − Q) = H_sys(Q) for PU on
        ``pin_curve(d, pinned)`` with H_t = ``pinned`` below H_foot (brentq; module docstring),
        its standby states checked there (``state_problem``)."""
        if pinned >= self.open_head():
            raise ValueError("at or above the foot the pin holds at d")

        def gap(q: float) -> float:
            return pin_head(self.d, pinned, q) - self.head(q)

        q_star = float(brentq(gap, 0.0, self.d * (1.0 - 1.0e-12), xtol=1.0e-15, rtol=1.0e-14))
        problem = self.state_problem(q_star)
        if problem is not None:
            raise ValueError(problem)
        return q_star


# --------------------------------------------------------------------------- Q3

Q3_SUCTION = Line(BORE, 6.0, (("entrance_sharp", 1),))  # L1: R1 → PU:suction
Q3_DISCHARGE = Line(BORE, 10.0, (("elbow_90_lr", 1),))  # L2: PU:discharge → T1:run_inlet
Q3_DELIVERY_IN = Line(BORE, 10.0)  # L3: T1:run_outlet → VF:inlet
Q3_DELIVERY_OUT = Line(BORE, 20.0, (("elbow_90_lr", 1), ("exit", 1)))  # L4: VF:outlet → R2
Q3_SUPPLY_IN = Line(BORE, 5.0)  # L5: S3 → VP:inlet
Q3_SUPPLY_OUT = Line(BORE, 5.0)  # L6: VP:outlet → T1:branch

Q3_H_R1 = 3.0
"""m: R1's head (elevation 0, level 3 m; test inputs)."""
Q3_H_R2 = 20.0
"""m: R2's head (elevation 17, level 3 m)."""
Q3_SETPOINT = 0.03
"""m³/s: VF's setpoint q_f (a test input)."""
Q3_SUPPLY = 0.009
"""m³/s: S3's supply s (a test input); the limit q_f − s = 0.021 m³/s lies between two flows of
the default grid (0 to 1.2 × 0.045 × 1 = 0.054 m³/s, 41 points, steps of 0.00135: 0.02025 and
0.0216)."""
Q3_PRV_SETTING = 3.0e5
"""Pa (gauge): VP's setpoint (a test input): h_set,VP(0) = 1 + 3·10⁵/(998 g) = 31.65 m, 7.32 m
of head across PU above the foot at the limit (the segment)."""


@dataclass(frozen=True)
class SegmentAtSwitch:
    """Network Q3 (module docstring)."""

    q_f: float = Q3_SETPOINT
    s: float = Q3_SUPPLY
    p_vp: float = Q3_PRV_SETTING

    element_id: ClassVar[str] = "VF"
    node_ids: ClassVar[tuple[str, ...]] = ("S3",)

    @property
    def limit(self) -> float:
        """q_L = q_f − s."""
        return self.q_f - self.s

    def fcv(self) -> ControlValve:
        return control_valve("VF", 1.0, "fcv", self.q_f)

    def prv(self) -> ControlValve:
        return control_valve("VP", 1.0, "prv", self.p_vp)

    def project(self, duty_curve: PumpCurve | None = None, order: Order = "as listed") -> Project:
        """The network with PU on ``duty_curve`` (``curve_b`` by default: it sets the default
        range, 0 to 0.054 m³/s), its components and connections in ``order``."""
        duty = curve_b() if duty_curve is None else duty_curve
        components: list[Component] = [
            reservoir("R1", 0.0, 3.0),
            pump("PU", 0.5, duty.id),
            ideal_tee("T1", 1.0),
            self.fcv(),
            reservoir("R2", 17.0, 3.0),
            assigned_flow("S3", 1.0, -self.s),
            self.prv(),
        ]
        connections = [
            Q3_SUCTION.connect("L1", "R1:port_1", "PU:suction"),
            Q3_DISCHARGE.connect("L2", "PU:discharge", "T1:run_inlet"),
            Q3_DELIVERY_IN.connect("L3", "T1:run_outlet", "VF:inlet"),
            Q3_DELIVERY_OUT.connect("L4", "VF:outlet", "R2:port_1"),
            Q3_SUPPLY_IN.connect("L5", "S3:port_1", "VP:inlet"),
            Q3_SUPPLY_OUT.connect("L6", "VP:outlet", "T1:branch"),
        ]
        components, connections = _ordered(order, components, connections)
        return make_project(
            f"ref-q3-{order.replace(' ', '-')}",
            "A pump through an FCV at its switch; a supply entering through a PRV",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[duty],
        )

    @staticmethod
    def pump_lines(q: float) -> float:
        """h_L1(q) + h_L2(q): the forced flow's own lines, R1 → PU → T1."""
        return Q3_SUCTION.head_loss(q, NU) + Q3_DISCHARGE.head_loss(q, NU)

    def delivery(self, q_v: float) -> float:
        """h_L3 + h_VF + h_L4 at VF's flow q_v, VF fully open (ideal: K = 0 at its inlet's bore,
        ``element_laws.valve_k``)."""
        k_open = el.valve_k("fcv", None, BORE)
        return (
            Q3_DELIVERY_IN.head_loss(q_v, NU)
            + el.valve_loss(k_open, q_v, BORE)
            + Q3_DELIVERY_OUT.head_loss(q_v, NU)
        )

    def egl_t1(self, q: float) -> float:
        """EGL(T1) = H_R2 + h_L3(q + s) + h_L4(q + s) with VF open, 0 ≤ q ≤ q_L."""
        return Q3_H_R2 + self.delivery(q + self.s)

    def head(self, q: float) -> float:
        """H_sys(q) = EGL(T1) + h_L2(q) + h_L1(q) − H_R1 for 0 ≤ q < q_L (VF open)."""
        if not q < self.limit:
            raise ValueError(f"q {q} is not below the limit {self.limit}")
        return self.egl_t1(q) + self.pump_lines(q) - Q3_H_R1

    def open_head(self) -> float:
        """H_open = H_R2 + h_L3(q_f) + h_L4(q_f) + h_L2(q_L) + h_L1(q_L) − H_R1: the foot of the
        segment, VF fully open at its setpoint (the held state's head, the point's one head)."""
        egl_open = Q3_H_R2 + self.delivery(self.q_f)
        return egl_open + self.pump_lines(self.limit) - Q3_H_R1

    def setting_head(self) -> float:
        """h_set,VP(s) = z_VP + p_VP/(ρg) + v_L6(s)²/(2g) at VP's outlet port."""
        z = el.port_elevation(self.prv(), "outlet")
        return el.setpoint_head(z, self.p_vp, RHO, self.s, Q3_SUPPLY_OUT.d)

    def top_head(self) -> float:
        """H_top = h_set,VP(s) − h_L6(s) + h_L2(q_L) + h_L1(q_L) − H_R1: the top of the segment,
        VP's outlet at its setting."""
        egl_top = self.setting_head() - Q3_SUPPLY_OUT.head_loss(self.s, NU)
        return egl_top + self.pump_lines(self.limit) - Q3_H_R1

    def _prv_ports(self, egl_t1: float) -> tuple[float, float]:
        """VP's inlet and outlet EGLs with EGL(T1) given, VP open (ideal: no loss)."""
        h_out = egl_t1 + Q3_SUPPLY_OUT.head_loss(self.s, NU)
        return h_out, h_out

    def state_problem(self, q: float) -> str | None:
        """None when, at the forced flow 0 ≤ q < q_L, VF is open by fcvstatus (q + s within its
        setpoint, the head across it not reversed) and VP open by prvstatus (its outlet
        STATE_MARGIN below h_set,VP(s)), and every line carrying flow is turbulent."""
        if q > 0.0:
            for line in (Q3_SUCTION, Q3_DISCHARGE):
                dv.require_regime(q, line.d, NU, "turbulent")
        for line in (Q3_DELIVERY_IN, Q3_DELIVERY_OUT):
            dv.require_regime(q + self.s, line.d, NU, "turbulent")
        for line in (Q3_SUPPLY_IN, Q3_SUPPLY_OUT):
            dv.require_regime(self.s, line.d, NU, "turbulent")
        q_v = q + self.s
        h_out = Q3_H_R2 + Q3_DELIVERY_OUT.head_loss(q_v, NU)
        h_in = h_out + el.valve_loss(el.valve_k("fcv", None, BORE), q_v, BORE)
        fcv = el.valve_state_problem(self.fcv(), "open", q_v, h_in, h_out, RHO, 0.0, BORE, BORE)
        prv = self.prv_problem("open", self.egl_t1(q))
        named = [f"{n} {p}" for n, p in (("VF", fcv), ("VP", prv)) if p]
        return "; ".join(named) or None

    def prv_problem(self, state: str, egl_t1: float) -> str | None:
        """VP's rule (STATE_MARGIN) in ``state`` passing s, EGL(T1) given."""
        h_in, h_out = self._prv_ports(egl_t1)
        return el.valve_state_problem(
            self.prv(), state, self.s, h_in, h_out, RHO, el.STATE_MARGIN, BORE, BORE
        )

    def held_problem(self, head: float) -> str | None:
        """None when a head across PU at q_L is held by VF active (its drop δ = head − H_open at
        least STATE_MARGIN, passing q_f) and VP open (its outlet at least STATE_MARGIN below its
        setting): a state inside the segment, clear of both ends."""
        delta = head - self.open_head()
        egl_t1 = Q3_H_R2 + self.delivery(self.q_f) + delta
        h_in = egl_t1 - Q3_DELIVERY_IN.head_loss(self.q_f, NU)
        h_out = Q3_H_R2 + Q3_DELIVERY_OUT.head_loss(self.q_f, NU)
        fcv = el.valve_state_problem(
            self.fcv(), "active", self.q_f, h_in, h_out, RHO, el.STATE_MARGIN, BORE, BORE
        )
        prv = self.prv_problem("open", egl_t1)
        named = [f"{n} {p}" for n, p in (("VF", fcv), ("VP", prv)) if p]
        return "; ".join(named) or None

    def duty(self) -> tuple[float, float]:
        """The case's own solve, PU on ``curve_b``: (q_L, H_b(q_L)), inside the segment
        (``held_problem``), PU running clearly below its shutoff head."""
        head = el.pump_head(curve_b(), 1.0, self.limit)
        problem = self.held_problem(head)
        if problem is not None:
            raise ValueError(problem)
        pump_problem = el.pump_state_problem(
            "on", curve_b(), 1.0, "running", self.limit, head, el.STATE_MARGIN
        )
        if pump_problem is not None:
            raise ValueError(f"PU {pump_problem}")
        return self.limit, head

    def pin_flow(self, pinned: float) -> float:
        """The forced-flow root Q* in (0, q_L) of H_t + b·(q_L − Q) = H_sys(Q) for PU on
        ``pin_curve(q_L, pinned)`` with H_t = ``pinned`` below H_open (brentq), VF and VP open
        there (``state_problem``)."""
        if pinned >= self.open_head():
            raise ValueError("at or above the foot the pin reaches q_L")

        def gap(q: float) -> float:
            return pin_head(self.limit, pinned, q) - self.head(q)

        q_star = float(brentq(gap, 0.0, self.limit * (1.0 - 1.0e-12), xtol=1.0e-15, rtol=1.0e-14))
        problem = self.state_problem(q_star)
        if problem is not None:
            raise ValueError(problem)
        return q_star
