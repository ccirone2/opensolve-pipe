"""Closed forms for slice C of the solver limits, inputs at the schema's bounds (docs/proposals/
solver-limits.md §5 SB-1, SB-3 and OP-1/OP-2; loose-ends.md §7 SB-1, SB-3, OP-1 and OP-2;
CLAUDE.md D4, D6, D7, D9, D12, D20; TSD §5.2; SDD §4.10, §4.11, §4.16).

Written from the proposal, the decisions, the models (``models/components.py``,
``models/fluids.py``, ``models/project.py``, ``models/results.py``) and the contract by a tester
who did not read ``services/``; nothing here imports ``opensolve_pipe.services``. The laws are the
suite's own: ``line.Line`` (Darcy–Weisbach, f = 64/Re laminar and ``fluids.friction.Colebrook``
turbulent, through ``derivations``), ``element_laws.valve_k`` (a Cv or Kv from its definition, K =
2ΔP_ref A²/(ρ_ref Q_ref²), Q_ref the coefficient in US gpm at 1 psi or m³/h at 1 bar of the
reference water fluids' ``Kv_to_K`` documents) and ``valve_loss`` (h = K Q|Q|/(2gA²)),
``element_laws.valve_move`` and ``valve_state_problem`` (EPANET 2.2's cvstatus in EGL form, the
cracking head h_c = Δp_c/(ρg)), and ``derivations_orifice``'s 60-digit transcription of ISO
5167-2:2003 eq. (4) (``ExactEq4``, equal to fluids' ``C_Reader_Harris_Gallagher`` within 10⁻¹³,
``test_orifice_refusal_bounds``) with K(C) of the pressure-loss relation fluids'
``discharge_coefficient_to_K`` documents (``exact_k``). g = ``fluids.constants.g``. Every
elevation, level, length, bore, roughness (4.5·10⁻⁵ m, a custom pipe), flow coefficient, assigned
flow, cracking pressure, discharge coefficient and fluid property is a test input.

SB-1. A nearly closed valve before a dead end or an assigned flow
-----------------------------------------------------------------

**The line** (``NearlyClosedLine``; loose-ends.md §7 SB-1's network)::

    R1 (z 0, level 10 m) → L1 (bore D, L_in) → V1 (gate, a tiny Cv or Kv, active)
        → L2 (bore D, L_out) → P1 (a plug)  or  AF1 (an assigned flow Q_AF out of the network)

in ``dv.FLUID_A`` (998 kg/m³, 1 mPa·s), every element at z 0. V1 is an isolation valve left open
(status active) with an entered coefficient so small that it nearly closes the line: its law is
h_V = c Q|Q|, c = K/(2gA²) on L1's bore (D9: a valve's K is referenced to its inlet pipe), and from
the coefficient's definition c = ΔP_ref/(ρ_ref g Q_ref²) on every bore (K ∝ A²).

**Before a plug.** P1 closes its port (``Plug``: a zero-flow boundary), so continuity at P1 gives
Q_L2 = 0, at V1 Q_V1 = Q_L2, and at L1's far end Q_L1 = Q_V1: every link carries 0. Every law has
zero loss at zero flow (Darcy–Weisbach h(0) = 0; h_V(0) = 0 at every finite c), so the energy
equations from R1 give every port the EGL H_R1 = z + level = 10 m, and with v = 0 every static
pressure is ρg(10 m − 0) = 97,870.367 Pa(g). V1 is open (an active isolation valve,
``el.valve_state_problem``) and passes 0. The answer is the same at every finite c > 0, and it is
the only steady state: the network is a tree with one fixed head (R1), continuity from the plug
fixes every flow, and each link's law then fixes every head from R1's. A valve set to "Closed
(isolated)" would close P1's side off instead, which then has no head (SDD §4.10); the open
valve's far side has R1's head, the upstream head minus the valve's loss at its flow, zero.

**Before an assigned flow.** AF1 takes Q_AF out of the network whatever the pressure there (SDD
§4.11; D12: a nodal demand, never a fixed head; R1 is the one fixed-pressure boundary).
Continuity at AF1, V1 and L1's far end gives Q_L1 = Q_V1 = Q_L2 = Q_AF, and the energy equations
from R1 give

    H(V1:inlet)  = H_R1 − h_L1(Q_AF)
    H(V1:outlet) = H(V1:inlet) − c Q_AF|Q_AF|
    H(AF1)       = H(V1:outlet) − h_L2(Q_AF),

the far side's heads the near side's minus the valve's own loss at the assigned flow (a fall of
1.8·10⁶ m to 1.5·10¹⁵ m in these cases): unique, as above, with the flows fixed by continuity
from AF1. Static pressures p = ρg(H − z − v²/2g), v in the connected pipe (design §1.1). The far
side's absolute pressure p_atm + p is far below 0 Pa, so the solve flags it, never refuses it
(GOALS §4.6): ``BELOW_VAPOR_PRESSURE`` (invalid) at V1:outlet and AF1:port_1, a port of a fluid
without a vapor pressure at or below 0 Pa absolute (SDD §4.10, §4.11; p_atm =
``fluids.atmosphere.ATMOSPHERE_1976(0).P``, site elevation 0), and at no other port (V1:inlet and
R1 stand near 2·10⁵ Pa absolute).

**The cases** (test inputs; c from the definitions above):

==========  =====  ===============  =======================  ==========  =========
label       D (m)  L_in, L_out (m)  coefficient              end (m³/s)  c (s²/m⁵)
==========  =====  ===============  =======================  ==========  =========
plug-1m     1      10, 1            Cv 0.025                 plug        2.83·10¹¹
plug-c1e19  0.1    10, 10           Cv 4.204263096004469e-6  plug        1.00·10¹⁹
plug-kv     0.1    10, 10           Kv 1e-10                 plug        1.32·10²⁸
af-1m-1     1      10, 1            Cv 0.01                  AF 0.001    1.77·10¹²
af-1m-10    1      10, 1            Cv 0.01                  AF 0.01     1.77·10¹²
af-c1e19    0.1    10, 10           Cv 3.47e-6               AF 0.01     1.47·10¹⁹
==========  =====  ===============  =======================  ==========  =========

plug-1m is loose-ends.md §7 SB-1's example (the 1 m valve at Cv 0.025), plug-c1e19 SB-2's (c = 10¹⁹
s²/m⁵ exactly in the records' arithmetic, where the step's matrix is singular without naming a
link), af-c1e19 SB-1's assigned-flow example (Cv 3.47·10⁻⁶); plug-kv and af-1m-1, af-1m-10 were
chosen here. Measured before slice C (HEAD bcdc71d, METHOD_VERSION 1.6.7 as committed, through
``POST /api/v1/solve``): every one ends not converged, "the linear system could not be solved
(singular matrix)", plug-1m and af-1m-10 naming V1 in Newton iteration 3, plug-kv in iteration 1,
af-c1e19 in iteration 3, plug-c1e19 and af-1m-1 with the plain message.

The head loss of L2 in af-c1e19 (0.16 m) is not resolved by the heads at its ends: near 1.5·10¹⁵ m
one unit in the last place of a double is 0.25 m, beyond D6's 0.01 m floor, so no arithmetic in
doubles can state that difference; ``loss_resolvable`` says where a connection's head loss is
checked (every other connection of these cases), its EGLs still within D6 at both ends.

SB-3. A check valve whose cracking head overflows
-------------------------------------------------

**The line** (``CheckValveLine``; loose-ends.md §7 SB-3's network)::

    R1 (z 0, level H1) → L1 (0.1 m, 10 m) → V1 (swing check, cracking 10⁶ Pa, active)
        → L2 (0.1 m, 10 m) → R2 (z 0, level H2)

forward H1 = 20 m, H2 = 1 m; reverse H1 = 1 m, H2 = 20 m; in a custom fluid of density 5·10⁻³⁰⁵
kg/m³ and FLUID_A's viscosity, 1 mPa·s (``models/fluids.py``: any density above 0 is accepted).

**The overflow.** A check valve opens once EGL_in − EGL_out exceeds its cracking head h_c =
Δp_c/(ρg) (design §5.2, ``el.valve_state_problem``). In binary64 fl(ρ·g) = 4.90·10⁻³⁰⁴ is a
positive normal double and 10⁶/fl(ρ·g) ≈ 2.04·10³⁰⁹ exceeds the largest double, so h_c is +∞
(IEEE 754: an overflow rounds to +∞ to nearest); so is (10⁶/ρ)/g, whose first quotient, 2·10³¹⁰,
already overflows, so the grouping does not decide it (``require_overflow``, with fluids' g). Each
reservoir's head is finite: z + level, with no surface pressure.

**The closed form.** cvstatus in EGL form (``el.valve_move``): a closed check valve opens only
where EGL_in − EGL_out − h_c > Htol; with h_c = +∞ that difference is −∞ at every finite pair of
heads, so a closed V1 stays closed; an open V1 has the same excess, below −Htol, and closes.
Closed is the one state the rule keeps, either way round (reversed, the head across it is
negative too). With V1 closed no link carries flow (each pipe ends at a reservoir and at the
closed valve), and each side holds its own reservoir's head: R1:port_1 and V1:inlet at H1,
V1:outlet and R2:port_1 at H2, static pressure ρg(H − 0) at each (v = 0), about 10⁻³⁰² Pa. This
is the finite side's answer carried to the edge: at 10⁻³⁰² kg/m³ (h_c = 1.02·10³⁰⁷ m, finite,
``FINITE_SIDE_DENSITY``) the same rule gives the same state and heads, the control. The results
(proposal §5 SB-3; SDD §4.10): V1 closed at flow 0; ``CHECK_VALVE_CLOSED`` (info) on V1 with
headDifference H1 − H2 = ±19 m, as on the finite side, and without crackingHead, which is not a
finite number (a detail that is not finite is left out); the words give the cracking head as above
the largest double, which prints at six digits as 1.79769e+308 (``LARGEST_DOUBLE_PRINT``); no
text says inf or nan, and every number is finite (JSON has none other).

Measured before slice C (HEAD bcdc71d): both directions end not converged, "the iteration
diverged (non-finite head loss): not a finite number in the law of 'V1' (head loss at a flow of
0.00239 m³/s; loss coefficient K/(2 g A²) = 1346.32 s²/m⁵)"; at 10⁻³⁰² kg/m³ both converge closed,
CHECK_VALVE_CLOSED with crackingHead 1.0197162129779284·10³⁰⁷ m.

OP-1/OP-2. The plate's reading at a reported zero flow
------------------------------------------------------

**The lines** (``ReadingPlate``; D20's documented plate, loose-ends.md §7 OP-1 and OP-2)::

    R1 (z 0, level H1) → L1 (0.2 m, 10 m) → O1 (bore 0.1 m, flange taps, entered C_e)
        → L2 (0.2 m, 10 m) → R2 (z 0, level H2)   or   → P1 (a plug)

- the documented plate: C_e = 2.0773717524832402·10⁻¹⁵³, the least double rule (d) accepts on
  this plate (D20), in 1000 kg/m³ and 10 Pa·s, at Maximum iterations 1000 (the schema's largest;
  D20 measured 507 iterations);
- OP-2's plate: C_e = 10⁻¹⁴, in FLUID_A, at the default 100;
each forward (H1 10 m, H2 0), reversed (H1 0, H2 10 m) and before a plug (H1 10 m).

**The law and the reading (D20).** h = EGL_in − EGL_out = K(C_L) v|v|/(2g), v = Q/A on D = 0.2 m,
K(C) = (S/(Cβ²) − 1)², S = √(1 − β⁴(1 − C²)), β = 0.5; C_L = C_e·r(Re_eff), r =
C_ISO(D and D/2)/C_ISO(flange) at Re_eff = max(Re_D, Re_lo), Re_lo = max(5000, 16000β²) = 5000.
The meter's reading is ISO 5167-2 eq. (1) with ε = 1, Δp = (1 − β⁴)/(C_M²β⁴)·ρv|v|/2, C_M = C_e as
entered (D20, *Reading and vena contracta*).

**The flow.** Between the reservoirs the plate takes the head the line leaves it, h = H1 − H2 −
h_L1(Q) − h_L2(Q), at Q* = sign(h)·√(|h|/(K/(2gA²))): K/(2gA²) is 1.7977·10³⁰⁸ s²/m⁵ (just below
the largest double) for the documented plate and 7.76·10³⁰ for OP-2's, so |Q*| is 2.36·10⁻¹⁵⁴ and
1.14·10⁻¹⁵ m³/s. At Q* Re_D is below 10⁻⁸, far below Re_lo, so C_L is held at Re_lo; the pipes'
laminar losses at Q* are below half a unit in the last place of 10 m, so h = ±10 m exactly in
binary64; and |Q*| is below the bound under which TSD §5.2 reports a flow as exactly 0 (10⁻¹² ×
max|Q| + 10⁻¹⁴ m³/s, max|Q| = |Q*| on a line), so the solve reports a flow of 0 beside a head loss
of ±10 m (``require_round_off_flow`` checks all three).

**The reading at that flow.** Eliminating ρv|v|/2 between the law and eq. (1) at the one flow Q*:

    ρ v|v|/2 = ρ g h / K(C_L)    ⇒    Δp = ρ g h (1 − β⁴)/(C_M² β⁴ K(C_L)),

an exact rearrangement of D20's two formulas (proposal §5 OP-1/OP-2), signed as h, as the flow.
In 60-digit decimal (``reading``): 97,952.948716… Pa for the documented plate, r(Re_lo)² = 0.998842
of its permanent loss ρgh = 98,066.5 Pa (K ≈ (1 − β⁴)/(C_L²β⁴) at so small a C), and 97,757.042…
Pa for OP-2's, of 97,870.367 Pa; reversed, the negatives, where the plate also raises
``CORRELATION_OUT_OF_RANGE`` with ``details.limit`` reverseFlow (SDD §4.16: the flow runs outlet →
inlet; proposal §5: "a negative h at a reported zero flow raises the reverse-flow
CORRELATION_OUT_OF_RANGE, as a negative flow does"). D6's 0.5 % (490 Pa) cannot tell the reading
from the permanent loss (0.116 % apart), so the test also checks the formula at the solve's own
reported head loss to 10⁻¹² (``reading_at``), as the suite's runner checks eq. (1) at a reported
flow.

**Before a plug.** Continuity at P1 makes every flow exactly 0, which TSD §5.2 reports as 0 (a
link in a dead-end tree, zero by continuity); every law has zero loss at zero flow, so every EGL is
10 m, h = 0 and the reading is 0: eq. (1) at Q = 0 and the form above at h = 0 agree (the
contract: "0 on a dead-end link", ``OrificeResult.differentialPressure``). This line is also an
SB-1 line, a plate whose K/(2gA²) is up to the largest double before a dead end.

Measured before slice C (HEAD bcdc71d): the documented plate converges (507 iterations forward,
509 reversed) at flow 0 and head loss ±10 m with ``differentialPressure`` null; OP-2's converges
(47, 48) with 0.0 Pa; neither reversed raises the reverse-flow flag; both plates before a plug end
not converged, singular in Newton iteration 1, naming O1.
"""

import decimal
import math
import sys
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from opensolve_pipe.models.components import CheckValve, FlowCoefficient
from opensolve_pipe.models.project import Project
from tests.reference import derivations as dv
from tests.reference import derivations_orifice as do
from tests.reference import element_laws as el
from tests.reference.case_format import (
    assigned_flow,
    check_valve,
    custom_fluid,
    flow_coefficient,
    isolation_valve,
    make_project,
    orifice,
    plug,
    reservoir,
)
from tests.reference.line import Line

G = dv.G
"""Standard gravity, m/s² (``fluids.constants.g``), the solver's g (design §1.3)."""
DBL_MAX = sys.float_info.max
"""The largest finite binary64 value, (2 − 2⁻⁵²)·2¹⁰²³."""
LARGEST_DOUBLE_PRINT = f"{DBL_MAX:.6g}"
"""'1.79769e+308': the largest double at the six significant digits the words print (proposal §5
SB-3: "above the largest double (1.79769e+308 m)")."""
ATMOSPHERE = dv.standard_atmosphere_pressure(0.0)
"""Pa absolute at site elevation 0 (US Standard Atmosphere 1976 via fluids, design §8)."""
HEAD_FLOOR = 0.01
"""m: D6's absolute floor on a head."""


def with_max_iterations(project: Project, n: int) -> Project:
    """The project with Maximum iterations n (``SolverOptions.max_iterations``, 10 to 1000)."""
    options = project.settings.solver_options.model_copy(update={"max_iterations": n})
    return project.model_copy(
        update={"settings": project.settings.model_copy(update={"solver_options": options})}
    )


def loss_resolvable(h_from: float, h_to: float) -> bool:
    """Whether doubles near these two heads can state a head loss to D6's floor: one unit in the
    last place of the larger head, twice (each end rounds), within 0.01 m (module docstring)."""
    return 2.0 * max(math.ulp(h_from), math.ulp(h_to)) <= HEAD_FLOOR


# --------------------------------------------------------------------------- SB-1

LEVEL = 10.0
"""m: R1's level above its elevation, z 0 (test input)."""


@dataclass(frozen=True)
class NearlyClosedLine:
    """R1 → L1 → V1 (gate, a tiny Cv or Kv) → L2 → a plug P1 (``demand`` None) or an assigned
    flow AF1 taking ``demand`` out (module docstring, SB-1)."""

    label: str
    d: float
    length_in: float
    length_out: float
    kind: Literal["Cv", "Kv"]
    value: float
    demand: float | None = None

    @property
    def line_in(self) -> Line:
        return Line(self.d, self.length_in)

    @property
    def line_out(self) -> Line:
        return Line(self.d, self.length_out)

    @property
    def resistance(self) -> FlowCoefficient:
        return flow_coefficient(self.kind, self.value)

    @property
    def k(self) -> float:
        """V1's K on L1's bore, from the coefficient's definition (``el.valve_k``)."""
        return el.valve_k("gate", self.resistance, self.d)

    @property
    def coefficient(self) -> float:
        """c = K/(2gA²), s²/m⁵: h_V = c Q|Q|."""
        return self.k / (2.0 * G * dv.area(self.d) ** 2)

    @property
    def flow(self) -> float:
        """Every link's flow: 0 before the plug, Q_AF before the assigned flow (continuity)."""
        return 0.0 if self.demand is None else self.demand

    @property
    def end(self) -> str:
        return "P1:port_1" if self.demand is None else "AF1:port_1"

    @property
    def nu(self) -> float:
        _, rho, mu = dv.FLUID_A
        return mu / rho

    def egl(self) -> dict[str, float]:
        """Every port's EGL from R1's along the line (module docstring)."""
        q = self.flow
        h_in = LEVEL - self.line_in.head_loss(q, self.nu)
        h_out = h_in - el.valve_loss(self.k, q, self.d)
        h_end = h_out - self.line_out.head_loss(q, self.nu)
        heads = {"R1:port_1": LEVEL, "V1:inlet": h_in, "V1:outlet": h_out, self.end: h_end}
        if not all(math.isfinite(h) for h in heads.values()):
            raise ValueError(f"{self.label}: a head is not finite")
        return heads

    def velocities(self) -> dict[str, float]:
        """The connected pipe's velocity at each port; a reservoir's port reports 0."""
        v = dv.velocity(self.flow, self.d)
        return {"R1:port_1": 0.0, "V1:inlet": v, "V1:outlet": v, self.end: v}

    def pressures(self) -> dict[str, float]:
        """Static gauge pressure p = ρg(H − z − v²/2g) at every port (z 0)."""
        _, rho, _ = dv.FLUID_A
        v = self.velocities()
        return {key: dv.static_pressure(rho, h, 0.0, v[key]) for key, h in self.egl().items()}

    def flows(self) -> dict[str, float]:
        return {"L1": self.flow, "L2": self.flow}

    def valve_head_loss(self) -> float:
        """EGL(V1:inlet) − EGL(V1:outlet) = c Q|Q|."""
        return el.valve_loss(self.k, self.flow, self.d)

    def below_vapor(self) -> set[str]:
        """The components of the ports whose absolute pressure p_atm + p is at or below 0 Pa (the
        fluid has no vapor pressure): ``BELOW_VAPOR_PRESSURE``'s components (SDD §4.10)."""
        return {
            key.split(":")[0]
            for key, p in self.pressures().items()
            if key != "R1:port_1" and ATMOSPHERE + p <= 0.0
        }

    def project(self) -> Project:
        name, rho, mu = dv.FLUID_A
        far = plug("P1", 0.0) if self.demand is None else assigned_flow("AF1", 0.0, self.demand)
        return make_project(
            f"ref-schema-bounds-{self.label}",
            f"Nearly closed valve before a dead end or an assigned flow, {self.label}",
            custom_fluid(name, rho, mu),
            [
                reservoir("R1", 0.0, LEVEL),
                isolation_valve("V1", 0.0, "gate", resistance=self.resistance),
                far,
            ],
            [
                self.line_in.connect("L1", "R1:port_1", "V1:inlet"),
                self.line_out.connect("L2", "V1:outlet", self.end),
            ],
        )


NEARLY_CLOSED: tuple[NearlyClosedLine, ...] = (
    NearlyClosedLine("plug-1m", 1.0, 10.0, 1.0, "Cv", 0.025),
    NearlyClosedLine("plug-c1e19", 0.1, 10.0, 10.0, "Cv", 4.204263096004469e-6),
    NearlyClosedLine("plug-kv", 0.1, 10.0, 10.0, "Kv", 1.0e-10),
    NearlyClosedLine("af-1m-1", 1.0, 10.0, 1.0, "Cv", 0.01, 0.001),
    NearlyClosedLine("af-1m-10", 1.0, 10.0, 1.0, "Cv", 0.01, 0.01),
    NearlyClosedLine("af-c1e19", 0.1, 10.0, 10.0, "Cv", 3.47e-6, 0.01),
)
"""SB-1's six lines (module docstring's table)."""


# --------------------------------------------------------------------------- SB-3

CRACKING_PRESSURE = 1.0e6
"""Pa: V1's cracking pressure (test input; loose-ends.md §7 SB-3's)."""
OVERFLOW_DENSITY = 5.0e-305
"""kg/m³: a density at which Δp_c/(ρg) overflows (test input; ``require_overflow``)."""
FINITE_SIDE_DENSITY = 1.0e-302
"""kg/m³: a density at which Δp_c/(ρg) is finite, about 1.02·10³⁰⁷ m (test input, the control)."""
HIGH_LEVEL = 20.0
LOW_LEVEL = 1.0
"""m: the two reservoirs' levels (test inputs)."""
CHECK_LINE = Line(0.1, 10.0)
"""L1 and L2: 0.1 m bore, 10 m long (test inputs)."""


def cracking_heads(pressure: float, density: float) -> tuple[float, float]:
    """Δp_c/(ρg) in binary64 both ways it can be grouped: p/fl(ρ·g) and fl(p/ρ)/g."""
    return pressure / (density * G), pressure / density / G


def require_overflow(pressure: float, density: float) -> None:
    """Guard: fl(ρ·g) is a positive normal double, and Δp_c/(ρg) is +∞ either way it is grouped."""
    rho_g = density * G
    if not sys.float_info.min <= rho_g < DBL_MAX:
        raise ValueError(f"ρg = {rho_g!r} is not a positive normal double")
    if not all(h == math.inf for h in cracking_heads(pressure, density)):
        raise ValueError(f"Δp_c/(ρg) does not overflow at {density!r} kg/m³")


def require_finite(pressure: float, density: float) -> None:
    """Guard: Δp_c/(ρg) is finite either way it is grouped."""
    if not all(math.isfinite(h) for h in cracking_heads(pressure, density)):
        raise ValueError(f"Δp_c/(ρg) is not finite at {density!r} kg/m³")


@dataclass(frozen=True)
class CheckValveLine:
    """R1 → L1 → V1 (swing check, cracking CRACKING_PRESSURE, active) → L2 → R2 in a fluid of
    ``density`` (module docstring, SB-3); forward R1 high, reverse R2 high."""

    density: float
    forward: bool

    @property
    def label(self) -> str:
        return f"{'forward' if self.forward else 'reverse'}-{self.density:g}"

    @property
    def levels(self) -> tuple[float, float]:
        return (HIGH_LEVEL, LOW_LEVEL) if self.forward else (LOW_LEVEL, HIGH_LEVEL)

    @property
    def head_difference(self) -> float:
        """EGL(V1:inlet) − EGL(V1:outlet) with V1 closed: H1 − H2."""
        h1, h2 = self.levels
        return h1 - h2

    def valve(self) -> CheckValve:
        return check_valve("V1", 0.0, "check", cracking_pressure=CRACKING_PRESSURE)

    def cracking_head(self) -> float:
        """h_c = Δp_c/fl(ρ·g), m: +∞ at OVERFLOW_DENSITY."""
        return cracking_heads(CRACKING_PRESSURE, self.density)[0]

    def egl(self) -> dict[str, float]:
        """V1 closed: each side at its own reservoir's head."""
        h1, h2 = self.levels
        return {"R1:port_1": h1, "V1:inlet": h1, "V1:outlet": h2, "R2:port_1": h2}

    def pressures(self) -> dict[str, float]:
        """ρg(H − 0) at every port (no flow, v = 0)."""
        return {k: dv.static_pressure(self.density, h, 0.0, 0.0) for k, h in self.egl().items()}

    def closed_is_the_one_state(self) -> None:
        """Guard: cvstatus (``el.valve_move``) keeps V1 closed at zero flow and closes it open at
        any forward flow, at the closed form's heads; and the closed state is clearly the rules'
        (``el.valve_state_problem``, every inequality cleared by STATE_MARGIN)."""
        valve = self.valve()
        h1, h2 = self.levels
        if el.valve_move(valve, "closed", 0.0, h1, h2, self.density, el.HTOL) is not None:
            raise ValueError(f"{self.label}: a closed V1 would open")
        for q in (0.0, 1.0e-3, 1.0):
            if el.valve_move(valve, "open", q, h1, h2, self.density, el.HTOL) != "closed":
                raise ValueError(f"{self.label}: an open V1 would stay open at {q} m³/s")
        problem = el.valve_state_problem(
            valve, "closed", 0.0, h1, h2, self.density, el.STATE_MARGIN
        )
        if problem is not None:
            raise ValueError(f"{self.label}: V1 {problem}")

    def project(self) -> Project:
        h1, h2 = self.levels
        _, _, mu = dv.FLUID_A
        return make_project(
            f"ref-schema-bounds-check-{'fwd' if self.forward else 'rev'}",
            f"Check valve whose cracking head overflows, {self.label}",
            custom_fluid("Test liquid at the cracking-head edge (custom input)", self.density, mu),
            [reservoir("R1", 0.0, h1), self.valve(), reservoir("R2", 0.0, h2)],
            [
                CHECK_LINE.connect("L1", "R1:port_1", "V1:inlet"),
                CHECK_LINE.connect("L2", "V1:outlet", "R2:port_1"),
            ],
        )


def overflowing_check_line(forward: bool) -> CheckValveLine:
    """SB-3's line at OVERFLOW_DENSITY, guarded: h_c overflows, closed is V1's one state."""
    line = CheckValveLine(OVERFLOW_DENSITY, forward)
    require_overflow(CRACKING_PRESSURE, line.density)
    line.closed_is_the_one_state()
    return line


def finite_side_check_line(forward: bool) -> CheckValveLine:
    """The control at FINITE_SIDE_DENSITY, guarded: h_c finite, closed is V1's one state."""
    line = CheckValveLine(FINITE_SIDE_DENSITY, forward)
    require_finite(CRACKING_PRESSURE, line.density)
    line.closed_is_the_one_state()
    return line


# --------------------------------------------------------------------------- OP-1/OP-2

PLATE_PIPE = 0.2
PLATE_BORE = 0.1
PLATE_LENGTH = 10.0
"""m: D, d and each pipe's length (test inputs; D20's documented plate, β 0.5)."""
PLATE_TAPS = "flange"
DOCUMENTED_C = 2.0773717524832402e-153
"""D20's documented plate's entered C, the least double rule (d) accepts on it (test input)."""
OP2_C = 1.0e-14
"""loose-ends.md §7 OP-2's entered C (test input)."""
VISCOUS_LIQUID = ("Viscous liquid (custom input)", 1000.0, 10.0)
"""1000 kg/m³ at 10 Pa·s (test input; D20: the documented plate converges in it)."""
REPORTED_ZERO_RELATIVE = 1.0e-12
REPORTED_ZERO_ABSOLUTE = 1.0e-14
"""TSD §5.2: flows below 10⁻¹² × max |Q| + 10⁻¹⁴ m³/s are reported as exactly 0."""

Liquid = tuple[str, float, float]


@dataclass(frozen=True)
class ReadingPlate:
    """R1 → L1 → O1 (bore 0.1 m, flange taps, entered C) → L2 → R2, or → a plug P1
    (``dead_end``) (module docstring, OP-1/OP-2)."""

    label: str
    entered: float
    liquid: Liquid
    levels: tuple[float, float]
    dead_end: bool = False
    max_iterations: int = 100

    @property
    def rho(self) -> float:
        return self.liquid[1]

    @property
    def mu(self) -> float:
        return self.liquid[2]

    @property
    def head(self) -> float:
        """h = EGL(O1:inlet) − EGL(O1:outlet): H1 − H2 between the reservoirs (the pipes' losses
        at Q* vanish in binary64, ``require_round_off_flow``), 0 before the plug."""
        return 0.0 if self.dead_end else self.levels[0] - self.levels[1]

    @property
    def ratio(self) -> Decimal:
        """r(Re_lo) = C_ISO(D and D/2)/C_ISO(flange) at Re_lo, exactly (``do.ExactEq4``)."""
        eq4 = do.ExactEq4(PLATE_PIPE, PLATE_BORE)
        powers = do.reynolds_powers(do.exact_re_lo(PLATE_PIPE, PLATE_BORE))
        return eq4.ratio(PLATE_TAPS, powers)

    @property
    def held(self) -> Decimal:
        """C_L = C_e r(Re_lo), the C the round-off flow takes."""
        with decimal.localcontext(do.EXACT):
            return Decimal(self.entered) * self.ratio

    @property
    def loss_coefficient(self) -> Decimal:
        """K(C_L) (``do.exact_k``)."""
        return do.exact_k(PLATE_PIPE, PLATE_BORE, self.held)

    @property
    def re_lo(self) -> Decimal:
        return do.exact_re_lo(PLATE_PIPE, PLATE_BORE)

    def true_flow(self) -> Decimal:
        """Q* = sign(h)·√(|h|/(K/(2gA²))), m³/s; 0 before the plug."""
        if self.head == 0.0:
            return Decimal(0)
        with decimal.localcontext(do.EXACT):
            factor = do.loss_factor(PLATE_PIPE, PLATE_BORE, self.held)
            q = (abs(Decimal(self.head)) / factor).sqrt()
            return q if self.head > 0 else -q

    def reading_at(self, h: float) -> Decimal:
        """Δp = ρ g h (1 − β⁴)/(C_M² β⁴ K(C_L)), Pa, C_M = C_e (module docstring)."""
        with decimal.localcontext(do.EXACT):
            b4 = do.exact_beta(PLATE_PIPE, PLATE_BORE) ** 4
            c_m = Decimal(self.entered)
            return (
                Decimal(self.rho)
                * Decimal(G)
                * Decimal(h)
                * (1 - b4)
                / (c_m * c_m * b4 * self.loss_coefficient)
            )

    def reading(self) -> Decimal:
        """The reading at the closed form's head loss."""
        return self.reading_at(self.head)

    def require_round_off_flow(self) -> None:
        """Guard (module docstring): at Q* the solve reports a flow of 0 (TSD §5.2's bound, max |Q|
        = |Q*|), Re_D is below Re_lo (C_L held there), and each pipe's loss is below half a unit
        in the last place of |h| (h = H1 − H2 exactly)."""
        q = self.true_flow()
        with decimal.localcontext(do.EXACT):
            bound = Decimal(REPORTED_ZERO_RELATIVE) * abs(q) + Decimal(REPORTED_ZERO_ABSOLUTE)
            if not abs(q) < bound:
                raise ValueError(f"{self.label}: Q* = {q} is not reported as 0")
            re_d = 4 * Decimal(self.rho) * abs(q) / (do.exact_pi() * Decimal(PLATE_PIPE))
            if not re_d / Decimal(self.mu) < self.re_lo:
                raise ValueError(f"{self.label}: Re_D at Q* is not below Re_lo")
        if self.head == 0.0:
            return
        pipe = Line(PLATE_PIPE, PLATE_LENGTH)
        loss = abs(pipe.head_loss(float(q), self.mu / self.rho))
        if not 2.0 * loss < math.ulp(abs(self.head)) / 2.0:
            raise ValueError(f"{self.label}: the pipes' loss {loss!r} m shows in h")

    def project(self) -> Project:
        name, rho, mu = self.liquid
        h1, h2 = self.levels
        far = plug("P1", 0.0) if self.dead_end else reservoir("R2", 0.0, h2)
        end = "P1:port_1" if self.dead_end else "R2:port_1"
        line = Line(PLATE_PIPE, PLATE_LENGTH)
        project = make_project(
            f"ref-schema-bounds-plate-{self.label}",
            f"Orifice plate's reading at a reported zero flow, {self.label}",
            custom_fluid(name, rho, mu),
            [
                reservoir("R1", 0.0, h1),
                orifice("O1", 0.0, PLATE_BORE, discharge_coefficient=self.entered, taps=PLATE_TAPS),
                far,
            ],
            [line.connect("L1", "R1:port_1", "O1:inlet"), line.connect("L2", "O1:outlet", end)],
        )
        return with_max_iterations(project, self.max_iterations)


READING_PLATES: tuple[ReadingPlate, ...] = (
    ReadingPlate("documented", DOCUMENTED_C, VISCOUS_LIQUID, (10.0, 0.0), max_iterations=1000),
    ReadingPlate(
        "documented-reversed", DOCUMENTED_C, VISCOUS_LIQUID, (0.0, 10.0), max_iterations=1000
    ),
    ReadingPlate("op2", OP2_C, dv.FLUID_A, (10.0, 0.0)),
    ReadingPlate("op2-reversed", OP2_C, dv.FLUID_A, (0.0, 10.0)),
)
"""The plates between two reservoirs (module docstring)."""

DEAD_END_PLATES: tuple[ReadingPlate, ...] = (
    ReadingPlate(
        "documented-dead-end",
        DOCUMENTED_C,
        VISCOUS_LIQUID,
        (10.0, 0.0),
        dead_end=True,
        max_iterations=1000,
    ),
    ReadingPlate("op2-dead-end", OP2_C, dv.FLUID_A, (10.0, 0.0), dead_end=True),
)
"""The plates before a plug: no flow, h = 0, a reading of 0 (module docstring)."""
