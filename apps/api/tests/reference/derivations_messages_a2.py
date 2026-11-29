"""Closed forms for the messages of loose ends A2 (docs/proposals/loose-ends.md §3 CS-1, CS-2
and CS-3, §9 B2; CLAUDE.md D4, D6, D9, D10, D11; TSD §5.4 and §12 Open (Later) items 3 and 5;
SDD §4.10's ``PUMP_FLOW_REVERSAL`` and ``NOT_CONVERGED``).

Written from the proposal, the models (``models/components.py``, ``models/pumps.py``,
``models/project.py``, ``models/results.py``) and the contract by a tester who did not read
``services/``; nothing here imports ``opensolve_pipe.services``. The laws are the suite's own:
``line.Line`` (Darcy–Weisbach, f from ``fluids.friction.Colebrook`` (Colebrook 1939), the exit
K from ``fluids.fittings.exit_normal()``); ``element_laws.pump_head`` (SciPy's
``PchipInterpolator`` through the rated-speed points, the affinity laws H(Q) = s² H₀(Q/s),
design §2.2); ``element_laws.setpoint_head`` and ``valve_state_problem`` (EPANET 2.2 prvstatus
in EGL form, design §5.3). Every elevation, level, length, bore, roughness (4.5·10⁻⁵ m, a custom
pipe: fluids' free-text roughness lookup is never used), curve point, speed and setpoint is a
test input. The liquid is the suite's test liquid A, 998 kg/m³ and 1 mPa·s (``dv.FLUID_A``),
the water of CS-3's example ("5.05 m of water at 998 kg/m³").

Zero flow (CS-1, CS-2)
----------------------

Every pump case below ends with the pump held at no flow (D9: the pump's integral check), so
every connection carries Q = 0 and loses nothing: f (L/D) v|v|/(2g) and K v|v|/(2g) vanish at
v = 0. A reservoir's port EGL is its head H = z + level (design §1.2, gauge surface pressure 0,
D4), so wherever a pipe joins a port to a reservoir, that port's EGL is the reservoir's head.

**The line** (``PumpLine``, test_m3_solve.py's ``pump_line``)::

    R1 (z 0, level 2 m) → L1 (l1 of 0.1 m pipe) → PU (curve, speed s) → L2 (l2) → R2 (level h2)

With both sides open the head across PU is the static rise

    headRise = EGL(PU:discharge) − EGL(PU:suction) = H_R2 − H_R1      (``static_rise``)

and PU's closing rule (EPANET 2.2 pumpstatus on the EGL, TSD §5.4) holds it at no flow when
that exceeds its shutoff head s² H₀(0) (``element_laws.shutoff_head``: the PCHIP passes through
its first point, so H₀(0) is the first point's head).

**The foot-valve line** (``FootValveLine``, test_m3_solve.py's ``foot_valve_line``, CS-1's
example): R1 (2 m) → S1 (5 m) → CV (swing check, the foot valve) → S2 (5 m) → PU → L2 (200 m) →
R2 (40 m), PU on the falling curve 32/30/25/16 m at 0/0.01/0.02/0.03 m³/s. The static rise, 38
m, exceeds the 32 m shutoff, so PU is held at no flow; CV's rule (closed while the head across
it is below its cracking head 0) holds it shut with its outlet at the dead-headed pump's
suction, H_R2 − s² H₀(0) = 8 m, above its inlet's 2 m. PU runs dead-headed at its shutoff head
(TSD §5.4: "head s²·H₀(0), the closed-off side's EGL the other side's ± s²·H₀(0)"):
operatingHead = headRise = shutoffHead = 32 m, closedOff 'suction'. The same check valve on the
discharge side (R1 → 5 m → PU → 5 m → CV → 200 m → R2): CV's inlet would be at most H_R1 +
32 = 34 m < 40 m, so CV stays shut, PU's suction EGL is H_R1 = 2 m and its discharge 34 m,
closedOff 'discharge'. Both (foot valve CF and discharge check CV, test_m3_solve.py's
``test_pump_closed_off_on_both_sides_is_still_flagged``): every link carries 0, PU has no
result (its ports are closed off), and its flag carries shutoffHead 32 m and closedOff 'both'.
No check valve (R1 → 10 m → PU → 200 m → R2 40 m): headRise = 40 − 2 = 38 m, no closedOff.

The drooping curve's band (CS-2)
--------------------------------

The curve 30/31/28/20 m at 0/0.01/0.02/0.03 m³/s (CS-2's test input) rises from its shutoff
head to a peak and falls. On SciPy's PCHIP (Fritsch–Carlson 1980, the interpolant the
``PumpCurve`` model names: "a monotone piecewise cubic") each piece is monotone between its data
points and the slope is set to 0 at an interior point where the secants change sign, so the
interpolant's highest value over [0, 0.03] is its highest data point, 31 m at 0.01 m³/s; past
the last point the tangent line falls (the end slope is negative), and the curve has no flow
below 0. By the affinity laws (head × s², flow × s; design §2.2) the curve's peak at speed s is

    peakHead = s² × 31 m,   peakFlow = s × 0.01 m³/s                 (``curve_peak``)

(``peak_by_sampling`` checks this against the suite's PCHIP law sampled densely). The band of
CS-2 is s² H₀(0) < headRise ≤ peakHead: at s = 1, (30, 31] m; at s = 0.9, (0.81 × 30, 0.81 × 31]
= (24.3, 25.11] m, the peak at 0.009 m³/s. The cases keep headRise at least 0.3 m from each end
(far above the status head tolerance 10⁻⁴ m and STATE_MARGIN 0.05 m). With R1 at 2 m the line
R1 → 10 m → PU → 20 m → R2 has headRise = h2 − 2 m: 32.3 m gives 30.3 m (in the band, s = 1,
CS-2's example, whose running point on the falling part the proposal measured at 0.01138 m³/s);
33.6 m gives 31.6 m (above the peak); at s = 0.9, 26.7 m gives 24.7 m (in its band) and 27.6 m
and 32.3 m give 25.6 m and 30.3 m (above its peak 25.11 m; 30.3 m lies in the s = 1 band, so a
build that forgot the s² would call it a band case). The falling curve 32/30/25/16 does not
droop (its highest point is its first), so it has no band.

The speed-controlled pump (CLAUDE.md D11): PU with a flow setpoint 0.02 m³/s, minimum speed
0.5, maximum speed 0.9, on the drooping curve against h2 = 26.7 m. The setpoint needs more than
the drive can give: at 0.9 the curve's head at 0.02 m³/s is 0.81 H₀(0.0222) ≈ 22 m, below the
24.7 m static rise (asserted in the test from ``element_laws.pump_head``), so the drive is at its
maximum speed, and there PU closes as a fixed pump at 0.9 (TSD §5.4: "at maximum speed the result
is no flow (PUMP_FLOW_REVERSAL, invalid)"); the speed reported is 0.9, its band (24.3, 25.11].

Its minimum-speed negative (TSD §12 item 3, §5.4: "at minimum speed N2 closes against S_min
while C1 re-opens against S_max and the solve ends not converged"): the same curve, setpoint
0.002 m³/s, minimum speed 0.5, maximum 1, against h2 = 9.6 m (static rise 7.6 m, inside the
minimum speed's band (0.25 × 30, 0.25 × 31] = (7.5, 7.75] m). At 0.5 the curve's head at the
setpoint, 0.25 H₀(0.004), exceeds the static rise plus both lines' losses at 0.002 m³/s
(asserted), so the drive would pass more than its setpoint even at its minimum speed and sits
there, where N2 and C1 disagree: genuine status cycling, which the CS-3 rule must never call
"still converging".

The PRV spool (CS-3)
--------------------

CS-3's example (``PrvSpool``): R1 (z 0, level 50 m) → L1 (100 m of 0.1 m pipe) → V (an ideal PRV
at z 0, ``ControlValve`` without a resistance: K = 0 fully open, ``element_laws.default_valve_k``;
setpoint 49,424.5 Pa(g), the static gauge pressure at its outlet port) → L2 (a spool of L of 0.1
m pipe with one ``exit`` fitting, K = ``fluids.fittings.exit_normal()`` = 1, Rennels & Hudson
2012) → R2 (level 5 m). Active, V holds its outlet EGL at h_set(Q) = z_V + p_set/(ρg) + v²/(2g),
v on L2 (design §5.3; ``element_laws.setpoint_head``), so the steady flow is the root of

    h_set(Q) − h_L2(Q) = H_R2,   i.e.   f(Re) (L/D) v²/(2g) + (K_exit − 1) v²/(2g)
                                         = z_V + p_set/(ρg) − H_R2 = 5.05 − 5 = 0.05 m

(p_set/(ρg) = 49,424.5/(998 × 9.80665) = 5.0500 m), solved by ``brentq`` on ``line.Line``
(``spool_flow``); with K_exit = 1 the left side rises with Q from 0, so the root is unique. V is
active there when its inlet, H_R1 − h_L1(Q), clears h_set(Q) by STATE_MARGIN (prvstatus,
``element_laws.valve_state_problem``, asserted). TSD §12 item 5: the solver takes the velocity
head in h_set from the previous iteration, which contracts the flow error by about 1/r per
iteration, r = f L/D + K_exit the loss beyond V's port in L2's velocity heads
(``contraction_ratio``). For L = 0.3 m r ≈ 1.05 and for 1 m r ≈ 1.18: the default 100 iterations
end with the iteration still closing its gap (the proposal measured 'not converged' for both,
with largest flow changes 5.08·10⁻⁶ and 9.41·10⁻¹¹ m³/s, and 'converged, 340 iterations, PRV
active, 0.033955 m³/s' at 1000). A 5 m spool (r ≈ 2) converges at the default.

Spools shorter than about 0.2 m from R1 at 50 m let V open fully (the 100 m line cannot pass
the flow that would hold 5.05 m at the outlet), so the slower cases start higher: from R1 at 200
or 1000 m V stays active (asserted), at 6 to 11 m/s. A 0.1 m spool (r ≈ 1.017) falls by about
1/r per iteration at the default 100 iterations, slowly but in every iteration, and converges
when Maximum iterations is raised to 1000. At the schema's largest Maximum iterations, 1000
(``SolverOptions.max_iterations``, le=1000), a 0.13 m spool with the tolerance tightened to
10⁻¹² (``SolverOptions.tolerance``, gt=0; r ≈ 1.022) and a 0.05 m spool (r ≈ 1.008, (1/r)¹⁰⁰⁰ ≈
2·10⁻⁴) at the
default tolerance are still converging when the limit is reached.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.optimize import brentq

from opensolve_pipe.models.components import CheckValve, Component, ControlValve, PumpControl
from opensolve_pipe.models.project import Project, SolverOptions
from opensolve_pipe.models.pumps import PumpCurve
from tests.reference import derivations as dv
from tests.reference import element_laws as el
from tests.reference.case_format import (
    check_valve,
    control_valve,
    custom_fluid,
    flow_control,
    make_project,
    pump,
    pump_curve,
    reservoir,
)
from tests.reference.line import Line

FLUID_NAME, RHO, MU = dv.FLUID_A
NU = MU / RHO
"""m²/s: the test liquid A (998 kg/m³, 1 mPa·s; a test input)."""
D = 0.1
"""m: the bore of every pipe here (a test input)."""

FALLING = ((0.0, 32.0), (0.01, 30.0), (0.02, 25.0), (0.03, 16.0))
"""(m³/s, m): test_m3_solve.py's curve, highest at shutoff (it does not droop)."""
DROOPING = ((0.0, 30.0), (0.01, 31.0), (0.02, 28.0), (0.03, 20.0))
"""(m³/s, m): CS-2's drooping curve (a test input)."""

H_R1 = 2.0
"""m: R1's head in the pump lines (elevation 0, level 2 m)."""

# --------------------------------------------------------------------------- pump lines


def curve(points: Sequence[tuple[float, float]]) -> PumpCurve:
    return pump_curve("C1", points)


@dataclass(frozen=True)
class PumpLine:
    """R1 (2 m) → L1 → PU → L2 → R2 (h2), all at elevation 0 (test_m3_solve.py's pump_line);
    with ``control`` PU is speed-controlled and ``speed`` is its maximum (D11)."""

    points: tuple[tuple[float, float], ...]
    h2: float
    speed: float = 1.0
    control: PumpControl | None = None
    l1: float = 10.0
    l2: float = 20.0

    @property
    def suction(self) -> Line:
        return Line(D, self.l1)

    @property
    def discharge(self) -> Line:
        return Line(D, self.l2)

    def project(self) -> Project:
        components: list[Component] = [
            reservoir("R1", 0.0, H_R1),
            pump("PU", 0.0, "C1", speed=self.speed, control=self.control),
            reservoir("R2", 0.0, self.h2),
        ]
        connections = [
            self.suction.connect("L1", "R1:port_1", "PU:suction"),
            self.discharge.connect("L2", "PU:discharge", "R2:port_1"),
        ]
        return make_project(
            "ref-a2-pump-line",
            "A pump on a single line (loose ends A2)",
            custom_fluid(FLUID_NAME, RHO, MU),
            components,
            connections,
            pump_library=[curve(self.points)],
        )


def static_rise(h2: float) -> float:
    """H_R2 − H_R1: the head across a pump at zero flow with both its sides open (no line loses
    anything at Q = 0)."""
    return h2 - H_R1


def shutoff(points: Sequence[tuple[float, float]], speed: float) -> float:
    """s² H₀(0) (``element_laws.shutoff_head``)."""
    return el.shutoff_head(curve(points), speed)


def curve_peak(points: Sequence[tuple[float, float]], speed: float) -> tuple[float, float]:
    """(peakFlow, peakHead) at speed s: s × the flow and s² × the head of the curve's highest
    point (the PCHIP's highest value is a data point; affinity laws)."""
    flow, head = max(points, key=lambda p: p[1])
    return speed * flow, speed * speed * head


def droops(points: Sequence[tuple[float, float]]) -> bool:
    """Whether the curve's highest point lies above its shutoff head."""
    return max(h for _, h in points) > points[0][1]


def peak_by_sampling(
    points: Sequence[tuple[float, float]], speed: float, n: int = 30001
) -> tuple[float, float]:
    """The suite's PCHIP law s² H₀(Q/s) sampled at n flows from 0 to 1.2 × s × the last point's
    flow (beyond it, the falling end tangent): (flow, head) of the largest sample."""
    c = curve(points)
    flows = np.linspace(0.0, 1.2 * speed * points[-1][0], n)
    heads = [el.pump_head(c, speed, float(q)) for q in flows]
    k = int(np.argmax(heads))
    return float(flows[k]), float(heads[k])


DeadEnd = Literal["suction", "discharge", "both"]


@dataclass(frozen=True)
class FootValveLine:
    """CS-1's networks on the falling curve against R2 (40 m): a foot valve CV ('suction'), a
    discharge check valve CV ('discharge'), both (CF and CV), or none (None)."""

    closed: DeadEnd | None
    h2: float = 40.0

    def project(self) -> Project:
        suction, short, long_ = Line(D, 5.0), Line(D, 5.0), Line(D, 200.0)
        components: list[Component] = [
            reservoir("R1", 0.0, H_R1),
            pump("PU", 0.0, "C1"),
            reservoir("R2", 0.0, self.h2),
        ]
        valves: list[CheckValve] = []
        if self.closed == "suction":
            valves = [check_valve("CV", 0.0, "check")]
            connections = [
                suction.connect("S1", "R1:port_1", "CV:inlet"),
                short.connect("S2", "CV:outlet", "PU:suction"),
                long_.connect("L2", "PU:discharge", "R2:port_1"),
            ]
        elif self.closed == "discharge":
            valves = [check_valve("CV", 0.0, "check")]
            connections = [
                suction.connect("S1", "R1:port_1", "PU:suction"),
                short.connect("D1", "PU:discharge", "CV:inlet"),
                long_.connect("D2", "CV:outlet", "R2:port_1"),
            ]
        elif self.closed == "both":
            valves = [check_valve("CF", 0.0, "check"), check_valve("CV", 0.0, "check")]
            connections = [
                suction.connect("S1", "R1:port_1", "CF:inlet"),
                short.connect("S2", "CF:outlet", "PU:suction"),
                short.connect("D1", "PU:discharge", "CV:inlet"),
                long_.connect("D2", "CV:outlet", "R2:port_1"),
            ]
        else:
            connections = [
                Line(D, 10.0).connect("L1", "R1:port_1", "PU:suction"),
                long_.connect("L2", "PU:discharge", "R2:port_1"),
            ]
        return make_project(
            f"ref-a2-foot-{self.closed or 'none'}",
            "A pump against a static head above its shutoff (loose ends A2, CS-1)",
            custom_fluid(FLUID_NAME, RHO, MU),
            [*components, *valves],
            connections,
            pump_library=[curve(FALLING)],
        )


def controlled(setpoint: float, min_speed: float) -> PumpControl:
    return flow_control(setpoint, min_speed)


# --------------------------------------------------------------------------- PRV spool

PRV_SETPOINT = 49424.5
"""Pa (gauge): V's setpoint, CS-3's example (5.05 m of the 998 kg/m³ liquid)."""
H_R2_SPOOL = 5.0
"""m: R2's head in the spool network (elevation 0, level 5 m)."""
SCHEMA_MAX_ITERATIONS = 1000
"""``SolverOptions.max_iterations``'s largest allowed value (le=1000 in models/project.py)."""
DEFAULT_MAX_ITERATIONS = 100
"""``SolverOptions.max_iterations``'s default."""


@dataclass(frozen=True)
class PrvSpool:
    """R1 (r1) → L1 (100 m) → V (ideal PRV) → L2 (spool, exit) → R2 (5 m), all at elevation 0."""

    length: float
    max_iterations: int | None = None
    r1: float = 50.0
    tolerance: float | None = None

    @property
    def feed(self) -> Line:
        return Line(D, 100.0)

    @property
    def spool(self) -> Line:
        return Line(D, self.length, (("exit", 1),))

    def valve(self) -> ControlValve:
        return control_valve("V", 0.0, "prv", PRV_SETPOINT)

    def project(self) -> Project:
        project = make_project(
            "ref-a2-prv-spool",
            "A PRV on a short spool into a tank (loose ends A2, CS-3)",
            custom_fluid(FLUID_NAME, RHO, MU),
            [reservoir("R1", 0.0, self.r1), self.valve(), reservoir("R2", 0.0, H_R2_SPOOL)],
            [
                self.feed.connect("L1", "R1:port_1", "V:inlet"),
                self.spool.connect("L2", "V:outlet", "R2:port_1"),
            ],
        )
        options: dict[str, float] = {}
        if self.max_iterations is not None:
            options["max_iterations"] = self.max_iterations
        if self.tolerance is not None:
            options["tolerance"] = self.tolerance
        project.settings.solver_options = SolverOptions.model_validate(options)
        return project

    def held_head(self, q: float) -> float:
        """h_set(Q) = z_V + p_set/(ρg) + v²/(2g), v on L2 (design §5.3)."""
        return el.setpoint_head(0.0, PRV_SETPOINT, RHO, q, D)

    def spool_flow(self) -> float:
        """The root of h_set(Q) − h_L2(Q) = H_R2 (unique: with K_exit = 1 the residual falls
        from 0.05 m at Q = 0); guarded turbulent in both lines."""
        q = float(
            brentq(
                lambda q: self.held_head(q) - self.spool.head_loss(q, NU) - H_R2_SPOOL,
                1.0e-4,
                0.5,
                xtol=1.0e-15,
                rtol=4.0 * np.finfo(float).eps,
            )
        )
        dv.require_regime(q, D, NU, "turbulent")
        return q

    def active_problem(self, q: float) -> str | None:
        """None when prvstatus keeps V active at Q (its inlet H_R1 − h_L1(Q) clears h_set(Q)
        by STATE_MARGIN)."""
        h_in = self.r1 - self.feed.head_loss(q, NU)
        return el.valve_state_problem(
            self.valve(), "active", q, h_in, self.held_head(q), RHO, el.STATE_MARGIN, D, D
        )

    def contraction_ratio(self, q: float) -> float:
        """r = f L/D + K_exit: the loss beyond V's port in L2's velocity heads at Q (TSD §12
        item 5)."""
        velocity_head = self.spool.velocity(q) ** 2 / (2.0 * dv.G)
        return self.spool.head_loss(q, NU) / velocity_head
