"""Closed forms for the words of slice D of the solver limits (docs/proposals/solver-limits.md §3
D2 and D7; CLAUDE.md D4, D6, D7, D9, D10; TSD §5.4 and §12 Open (Later) item 5; SDD §4.10's
``PUMP_FLOW_REVERSAL`` and ``NOT_CONVERGED``).

Written from the proposal, the models (``models/components.py``, ``models/project.py``,
``models/results.py``) and the contract by a tester who did not read ``services/``; nothing here
imports ``opensolve_pipe.services``. The laws are the suite's own, as in
``derivations_messages_a2``: ``line.Line`` (Darcy–Weisbach, f from ``fluids.friction.Colebrook``
(Colebrook 1939), the exit K from ``fluids.fittings.exit_normal()`` = 1, Rennels & Hudson 2012);
``element_laws.pump_head`` (SciPy's ``PchipInterpolator`` through the curve's points, straight
end tangents beyond them, design §2.2); ``element_laws.setpoint_head``, ``valve_state_problem``,
``valve_move``, ``one_way_move`` and ``pump_move`` (EPANET 2.2's prvstatus, cvstatus and
pumpstatus in EGL form, design §5, hydstatus.c line numbers in their docstrings). Every
elevation, level, length, bore, roughness (4.5·10⁻⁵ m, a custom pipe), curve point and setpoint
is a test input; the liquid is the suite's test liquid A, 998 kg/m³ and 1 mPa·s
(``dv.FLUID_A``).

A pump dead-headed behind a PRV its rule closes (D7)
----------------------------------------------------

**The line** (``DeadHeadPrvLine``; the proposal's layout D, ``derivations_messages_a2``'s
``FootValveLine`` with a PRV in place of the discharge check valve)::

    R1 (z 0, level 2 m) → S1 (5 m) → PU → D1 (5 m) → V → D2 (200 m, one exit) → R2 (level 10 m)

PU is on the falling curve 32/30/25/16 m at 0/0.01/0.02/0.03 m³/s (``dm.FALLING``), speed 1, so
S = s²H₀(0) = 32 m (the PCHIP passes through its first point). V is an ideal PRV (K = 0 fully
open, ``element_laws.default_valve_k``) at elevation 0, set to 5 m of the liquid at its outlet
port: p_set = 5 m × ρ g (g = ``fluids.constants.g``, the g ``setpoint_head`` converts with), so
active it holds V's outlet EGL at h_set(Q) = 5 m + v²/(2g), v on D2 (design §5.3, D9: "PRV/PSV
setpoints are static pressures at the valve port"). The foot-valve variant
(``DeadHeadPrvLine(foot_valve=True)``) puts a swing check valve CF (cracking head h_c = 0) and a
second 5 m pipe on the suction: R1 → S1 → CF → S2 → PU → D1 → V → D2 → R2.

**Why V is closed: its rule keeps no other state.** EPANET 2.2's prvstatus in EGL form
(``element_laws.valve_move``, hydstatus.c lines 274–287), with H_R2 = 10 m:

1. *Active.* V's outlet would be at h_set(Q). A forward flow Q ≥ 0 into R2 needs V's outlet EGL
   to be H_R2 + h_D2(Q) = 10 m + (f L/D + K_exit) v²/(2g), and with K_exit = 1

       h_set(Q) − (H_R2 + h_D2(Q)) = −(H_R2 − 5 m) − f (L/D) v²/(2g) ≤ −5 m < 0,

   so no forward flow satisfies the active law: it drives R2's liquid back through V. The active
   state's flow Q₁ (``first_flow``) is the root, below zero, of h_set(Q) − h_D2(Q) = H_R2, that
   is (f L/D + K_exit + 1) v²/(2g) = 5 m on D2 (unique: the left side grows with |Q| from 0),
   and prvstatus closes a PRV on reverse flow, Q < −Qtol (lines 274, 280).
2. *Open.* An open, ideal V lets PU deliver forward (the static rise H_R2 − H_R1 = 8 m is below
   S = 32 m), and V's outlet EGL is then H_R2 + h_D2(Q) ≥ h_set(Q) + 5 m: prvstatus turns an
   open PRV active once h_out ≥ h_set + Htol (line 281), which is 1.
3. *Closed.* prvstatus moves a closed PRV to active only when h_in ≥ h_set + Htol and h_out <
   h_set − Htol (line 286), and to open only when h_in < h_set − Htol and h_in > h_out + Htol
   (line 287). At zero flow V's outlet is R2's 10 m (D2 loses nothing) and h_set(0) = 5 m, so the
   first needs 10 < 5 and the second h_out = 10 m < h_in < 5 m: neither holds, whatever head V's
   inlet takes. Closed is the one state V's rule keeps.

**Why PU is held at no flow, dead-headed.** The solve starts with V active (TSD §5.6: a series
PRV "starts active (in the initial state …)") and PU open (vfd-pump-modes.md §7.3: "the fixed
pump starts OPEN"). In that state the flow everywhere is Q₁ < 0 (1. above: the active V fixes the
flow by its outlet side alone), and PU's lift is its law at Q₁, s² H₀(Q₁/s): on the PCHIP's
start tangent, which falls with Q, so H(Q₁) > S (``first_lift``, asserted ≥ S + STATE_MARGIN).
pumpstatus closes PU there, on the lift above S + Htol and on the reverse flow (its integral
check; ``pump_move``), and in the same update prvstatus closes V; in the variant cvstatus closes
CF, open, on the same reverse flow (``one_way_move``, lines 194, 199; started closed, nothing
would open it: the re-test below keeps it so). The proposal measured that history on 1.6.6 ("in
the first state the PRV's active law drove reverse flow (gain 32.62 > 32); then the pump and the
PRV closed together"). Closed elements beside a closed-off section are re-tested against the heads
that section can take at zero flow (D9, the fourth deliberate departure: difference
constraints). PU's discharge section (PU:discharge, D1, V:inlet) at a free level H_B, and in the
variant its suction section (CF:outlet, S2, PU:suction) at H_A, keep every closed element closed
where

    PU:  H_B − H_A ≥ S − Htol   (pumpstatus re-opens a closed pump once S − lift > Htol),
    V:   any H_B                (3. above),
    CF:  H_R1 − H_A − h_c ≤ Htol (cvstatus opens a closed check valve above h_c + Htol),

with H_A = H_R1 = 2 m on layout D (S1 at zero flow). These have a solution (H_A = 2 m, H_B =
34 m), so nothing re-opens.

**What is reported.** Every link carries Q = 0. A section closed off from every fixed-pressure
boundary carries no flow and has no head: its ports are absent from ``nodeResults`` and a valve
with a port there may have no result, an ``ISOLATED_SECTION`` flag then naming it (SDD §4.10;
the suite's runner reads it so, ``test_reference_cases.py``). On layout D that section is
PU:discharge and V:inlet; the ports with heads are R1:port_1 and PU:suction at H_R1 = 2 m (S1 at
zero flow) and V:outlet and R2:port_1 at H_R2 = 10 m (D2 at zero flow). TSD §5.4 reports PU
dead-headed ("head s²·H₀(0), the closed-off side's EGL the other side's ± s²·H₀(0)": the level
H_B = H_R1 + S = 34 m the re-test reads, not a reported port head, as CS-1's discharge case
already shows): status no_flow, operatingHead = S = 32 m; its PUMP_FLOW_REVERSAL keeps headRise
= shutoffHead = 32 m and gains closedOff 'discharge' (SDD §4.10). In the variant the closed-off
sections are CF:outlet and PU:suction, and PU:discharge and V:inlet; R1:port_1 and CF:inlet are
at 2 m, V:outlet and R2:port_1 at 10 m; PU has no result (both sides closed off, TSD §5.4), its
flag keeps shutoffHead 32 m with closedOff 'both', and CF raises CHECK_VALVE_CLOSED (SDD §4.10).
In neither is the pump's check what holds the flow at zero (V's rule does), and nothing reverses:
the head across PU with V open would be the static rise, 8 m, below its 32 m shutoff head. The
words of 1.6.6 ("flow would reverse, and the pump's check holds it at zero"; "the system head
exceeds its shutoff head") are false here, the proposal's D7.

Two PRVs in series on 0.3 m spools (D2)
---------------------------------------

**The line** (``PrvSeries``; CS-3's ``dm.PrvSpool`` with a second PRV ahead of it)::

    R1 (z 0, level 80 m) → L1 (100 m) → V1 (PRV, 300 kPa(g)) → L2 (spool 0.3 m)
        → V2 (PRV, 49,424.5 Pa(g), CS-3's) → L3 (spool 0.3 m, one exit) → R2 (level 5 m)

Both PRVs ideal, at elevation 0; every pipe 0.1 m bore. With both active (asserted below), V2
holds its outlet EGL at h_set2(Q) = 49,424.5/(ρg) + v²/(2g) = 5.05 m + v²/(2g), v on L3, so the
flow is the root of

    h_set2(Q) − h_L3(Q) = H_R2,  i.e.  f(Re) (L/D) v²/(2g) + (K_exit − 1) v²/(2g) = 0.05 m

(``flow``): V2, L3 and R2 are CS-3's 0.3 m spool, so the flow is that spool's
(``dm.PrvSpool(0.3).spool_flow()``, asserted equal). V1 holds its outlet EGL at h_set1(Q) =
300,000/(ρg) + v²/(2g) (v on L2), V2's inlet is h_set1(Q) − h_L2(Q) and V1's inlet H_R1 −
h_L1(Q). Each PRV is active there by prvstatus (``valve_state_problem``, every inequality cleared
by STATE_MARGIN): V1's inlet clears h_set1 by about 31.7 m and V2's inlet clears h_set2 by
about 25.6 m. TSD §12 item 5: the velocity head in an active PRV's h_set is taken from the previous
iteration, which contracts the flow error by about 1/r per iteration, r = f L/D + K_exit on V2's
spool in its velocity heads (≈ 1.052, ``contraction_ratio``), as for CS-3's 0.3 m spool:
(1/r)¹⁰⁰ ≈ 6·10⁻³ leaves the default 100 iterations short, while (1/r)¹⁰⁰⁰ ≈ 6·10⁻²³ does not. The
proposal measured on 1.6.6: not converged at 100, "keep returning to this state (control
valves: V1)", the final inner solve falling by a ratio 0.955 in every iteration and converging
from its start in 373; the project converged at Maximum iterations 1000 (340 iterations). D2's
contract: at 100 the words say the solve was still converging and name Maximum iterations; at
1000 the values are as before.
"""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from opensolve_pipe.models.components import CheckValve, Component, ControlValve
from opensolve_pipe.models.project import Project, SolverOptions
from tests.reference import derivations as dv
from tests.reference import derivations_messages_a2 as dm
from tests.reference import element_laws as el
from tests.reference.case_format import (
    check_valve,
    control_valve,
    custom_fluid,
    make_project,
    pump,
    reservoir,
)
from tests.reference.line import Line

RHO = dm.RHO
NU = dm.NU
D = dm.D

# --------------------------------------------------------------------------- D7

H_R2_DEAD = 10.0
"""m: R2's head behind the PRV (elevation 0, level 10 m; a test input)."""
SET_HEAD = 5.0
"""m: V's setting, 5 m of the liquid at its outlet port (a test input)."""
DEAD_SETPOINT = SET_HEAD * RHO * dv.G
"""Pa (gauge): V's setpoint, SET_HEAD × ρ g (≈ 48,935 Pa(g))."""


@dataclass(frozen=True)
class DeadHeadPrvLine:
    """R1 (2 m) → S1 → [CF → S2 →] PU → D1 → V (PRV, 5 m) → D2 (exit) → R2 (10 m), all at
    elevation 0; PU on ``dm.FALLING`` at speed 1; the foot valve CF where ``foot_valve``."""

    foot_valve: bool = False

    @property
    def discharge(self) -> Line:
        """D2: 200 m of 0.1 m pipe into R2, with its exit loss (K_exit = 1)."""
        return Line(D, 200.0, (("exit", 1),))

    def valve(self) -> ControlValve:
        return control_valve("V", 0.0, "prv", DEAD_SETPOINT)

    def foot(self) -> CheckValve:
        return check_valve("CF", 0.0, "check")

    def project(self) -> Project:
        short = Line(D, 5.0)
        components: list[Component] = [
            reservoir("R1", 0.0, dm.H_R1),
            pump("PU", 0.0, "C1"),
            self.valve(),
            reservoir("R2", 0.0, H_R2_DEAD),
        ]
        if self.foot_valve:
            components.append(self.foot())
            suction = [
                short.connect("S1", "R1:port_1", "CF:inlet"),
                short.connect("S2", "CF:outlet", "PU:suction"),
            ]
        else:
            suction = [short.connect("S1", "R1:port_1", "PU:suction")]
        connections = [
            *suction,
            short.connect("D1", "PU:discharge", "V:inlet"),
            self.discharge.connect("D2", "V:outlet", "R2:port_1"),
        ]
        return make_project(
            f"ref-sl-dead-prv-{'foot' if self.foot_valve else 'line'}",
            "A pump dead-headed behind a PRV its rule closes (solver limits D7)",
            custom_fluid(dm.FLUID_NAME, RHO, dm.MU),
            components,
            connections,
            pump_library=[dm.curve(dm.FALLING)],
        )

    def held_head(self, q: float) -> float:
        """h_set(Q) = z_V + p_set/(ρg) + v²/(2g), v on D2 (design §5.3)."""
        return el.setpoint_head(0.0, DEAD_SETPOINT, RHO, q, D)

    def active_residual(self, q: float) -> float:
        """h_set(Q) − (H_R2 + h_D2(Q)): zero where the active V's outlet law holds at Q."""
        return self.held_head(q) - self.discharge.head_loss(q, NU) - H_R2_DEAD

    def first_flow(self) -> float:
        """Q₁: the flow of the state with V active, the root of ``active_residual`` (negative:
        it is ≤ −5 m at every Q ≥ 0, −5 m at Q = 0, and rises with |Q| below zero); guarded
        turbulent on D2."""
        q = float(
            brentq(
                self.active_residual,
                -0.5,
                -1.0e-6,
                xtol=1.0e-15,
                rtol=4.0 * np.finfo(float).eps,
            )
        )
        dv.require_regime(q, D, NU, "turbulent")
        return q

    def first_lift(self) -> float:
        """PU's lift in the state with V active: its law at Q₁, s² H₀(Q₁/s) on the PCHIP's
        start tangent (``element_laws.pump_head``)."""
        return el.pump_head(dm.curve(dm.FALLING), 1.0, self.first_flow())


# --------------------------------------------------------------------------- D2

R1_SERIES = 80.0
"""m: R1's head ahead of the two PRVs (elevation 0, level 80 m; a test input)."""
V1_SETPOINT = 300000.0
"""Pa (gauge): V1's setpoint (≈ 30.64 m of the liquid; a test input)."""


@dataclass(frozen=True)
class PrvSeries:
    """R1 (80 m) → L1 (100 m) → V1 (PRV) → L2 (spool) → V2 (PRV) → L3 (spool, exit) → R2
    (5 m), all at elevation 0, Maximum iterations as given."""

    max_iterations: int
    length: float = 0.3

    @property
    def feed(self) -> Line:
        return Line(D, 100.0)

    @property
    def between(self) -> Line:
        """L2: the spool from V1's outlet to V2's inlet (no fittings)."""
        return Line(D, self.length)

    @property
    def spool(self) -> Line:
        """L3: CS-3's spool from V2's outlet into R2, with its exit loss."""
        return Line(D, self.length, (("exit", 1),))

    def first(self) -> ControlValve:
        return control_valve("V1", 0.0, "prv", V1_SETPOINT)

    def second(self) -> ControlValve:
        return control_valve("V2", 0.0, "prv", dm.PRV_SETPOINT)

    def project(self) -> Project:
        project = make_project(
            "ref-sl-prv-series",
            "Two PRVs in series on short spools into a tank (solver limits D2)",
            custom_fluid(dm.FLUID_NAME, RHO, dm.MU),
            [
                reservoir("R1", 0.0, R1_SERIES),
                self.first(),
                self.second(),
                reservoir("R2", 0.0, dm.H_R2_SPOOL),
            ],
            [
                self.feed.connect("L1", "R1:port_1", "V1:inlet"),
                self.between.connect("L2", "V1:outlet", "V2:inlet"),
                self.spool.connect("L3", "V2:outlet", "R2:port_1"),
            ],
        )
        project.settings.solver_options = SolverOptions.model_validate(
            {"max_iterations": self.max_iterations}
        )
        return project

    def held_head_1(self, q: float) -> float:
        """h_set1(Q): V1's outlet EGL while active, v on L2 (design §5.3)."""
        return el.setpoint_head(0.0, V1_SETPOINT, RHO, q, D)

    def held_head_2(self, q: float) -> float:
        """h_set2(Q): V2's outlet EGL while active, v on L3."""
        return el.setpoint_head(0.0, dm.PRV_SETPOINT, RHO, q, D)

    def flow(self) -> float:
        """The root of h_set2(Q) − h_L3(Q) = H_R2 (unique: with K_exit = 1 the residual falls
        from 0.05 m at Q = 0); guarded turbulent."""
        q = float(
            brentq(
                lambda q: self.held_head_2(q) - self.spool.head_loss(q, NU) - dm.H_R2_SPOOL,
                1.0e-4,
                0.5,
                xtol=1.0e-15,
                rtol=4.0 * np.finfo(float).eps,
            )
        )
        dv.require_regime(q, D, NU, "turbulent")
        return q

    def heads(self, q: float) -> dict[str, float]:
        """Port EGLs with both PRVs active at Q: V1's inlet H_R1 − h_L1(Q), its outlet h_set1(Q),
        V2's inlet h_set1(Q) − h_L2(Q), its outlet h_set2(Q), R2's H_R2."""
        return {
            "V1:inlet": R1_SERIES - self.feed.head_loss(q, NU),
            "V1:outlet": self.held_head_1(q),
            "V2:inlet": self.held_head_1(q) - self.between.head_loss(q, NU),
            "V2:outlet": self.held_head_2(q),
            "R2:port_1": dm.H_R2_SPOOL,
        }

    def active_problems(self, q: float) -> list[str]:
        """What keeps either PRV from being clearly active at Q by prvstatus (empty: both are),
        each inequality cleared by STATE_MARGIN."""
        h = self.heads(q)
        problems = [
            el.valve_state_problem(
                valve,
                "active",
                q,
                h[f"{cid}:inlet"],
                h[f"{cid}:outlet"],
                RHO,
                el.STATE_MARGIN,
                D,
                D,
            )
            for cid, valve in (("V1", self.first()), ("V2", self.second()))
        ]
        return [p for p in problems if p is not None]

    def contraction_ratio(self, q: float) -> float:
        """r = f L/D + K_exit on L3 at Q, in its velocity heads (TSD §12 item 5)."""
        velocity_head = self.spool.velocity(q) ** 2 / (2.0 * dv.G)
        return self.spool.head_loss(q, NU) / velocity_head
