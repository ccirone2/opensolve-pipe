"""Component laws for the M3 reference cases, written from their definitions (design §2.2-2.4).

Used by the derivations (to solve the cases) and by ``network_check`` (to re-check them from the
project JSON). Independence (build-v1.md §5): nothing here imports ``opensolve_pipe.services``;
every coefficient is a cited library call or a definition written out below.

- Pump curve (design §2.2): ``scipy.interpolate.PchipInterpolator`` through the rated-speed
  points; outside [Q_min, Q_max] a straight line with the PCHIP's end-point slope (value and
  slope continuous). Affinity laws at speed ratio s: H(Q) = s² H₀(Q/s), NPSHr(Q) = s² NPSHr₀(Q/s)
  (the PumpCurve model: "Curves are fitted with a monotone piecewise cubic"). A flow-controlled
  pump (CLAUDE.md D11) follows this law at its solved or limit speed; its state rules are
  written out in ``controlled_pump_state_problem`` from proposal vfd-pump-modes.md §4.5, with
  rule A2 on the stable bracket's lowest head F(s_lo, Q_set) (§4.3, ``stable_min_speed``). A
  fixed-speed pump's status rule is EPANET 2.2's pumpstatus on the EGL with METHOD_VERSION
  1.6.5's hold of a pump that has no state consistent with it (CLAUDE.md D9;
  ``pump_state_problem``, ``held_running_problem``).
- Valve K (design §2.3) at the inner diameter of the pipe on the valve's inlet port: the Crane
  TP-410 full-bore K from ``fluids.fittings`` when no resistance is given (control valves: ideal,
  K = 0); a K as entered; Cv and Kv from their definitions (below), not from fluids' converters.
- Branch path losses (design §5.4): the four Crane TP-410 tee functions of ``fluids.fittings``
  (Crane 2009 via fluids 1.3.1) on the combined-flow velocity, and ``fluids.fittings.Darby3K``
  (Silverberg & Darby 1999) for a tee whose branch carries the combined flow.
- Equipment (docs/proposals/equipment-pressure-drop.md §1.1, decisions 4, 5 and 22): the loss of
  total pressure inlet → outlet is c Q|Q| on the EGL, c from the rating's own definition: a rated
  point (ΔP_r at Q_r of a fluid of density ρ_r) gives c = ΔP_r/(ρ_r g Q_r²); a Cv or Kv is the
  rated point 1 psi at Cv US gpm, or 1 bar at Kv m³/h, of the reference water below, c =
  ΔP_ref/(ρ_ref g Q_ref²). No pipe diameter enters c; its K on a bore d is 2 g A² c.
- Orifice plates (docs/proposals/orifice-plate.md §1.1, decisions 2-15): ISO 5167-2:2003's
  Reader-Harris/Gallagher equation (eq. 4) transcribed term by term below from the equation as
  the fluids 1.3.1 docstring of ``fluids.flow_meter.C_Reader_Harris_Gallagher`` prints it (with
  its code's 0.011 in the small-pipe term, proposal §3.2), evaluated at ISO's lowest Reynolds
  number below it (the hold, decision 7); the permanent loss is K(C_L) v|v|/2g on the inlet
  pipe's velocity, K the pressure-loss relation over ρv²/2 (the fluids docstring of
  ``discharge_coefficient_to_K``) written without cancellation; the meter's reading is ISO eq.
  (1) solved for Δp, ε = 1. Nothing here calls fluids' orifice functions: the self-checks pin
  the transcription to them.
- Pressure relief valves (docs/proposals/pressure-relief-valve.md §1.1, decisions 2-7, 12, 13):
  API 520's liquid equation Q = x·Kd·A·√(2Δp_t/ρ) in exact SI (the raw expression fluids'
  ``API520_A_l`` documents), at a lift x rising linearly from the set Δp_s to full lift at
  Δp_f = Δp_s(1 + op) (the convention the owner accepted, decision 3), on the total-pressure
  difference Δp_t = ρg(h − (z_in − z_out)), h the EGL drop (decision 5). Its inverse in the band
  is the largest root of the cubic u³ − Δp_s u − R Q = 0, u = √Δp_t, solved here by the
  trigonometric (three real roots) or hyperbolic (one) form of Chebyshev's cosine identity, not
  by Cardano's; the self-checks pin it to a brentq on the forward law and to a 60-digit Newton
  solve. API 526's areas are fluids' ``API526_A``; API 520's effective Kd is ``API520_A_l``'s
  default; ASME's overpressure (10 % or 3 psi) and scope (15 psi) are the proposal's cited
  values (Pentair TP-V300, decision 6).
"""

import inspect
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import fluids.fittings
import fluids.piping
import fluids.safety_valve
from CoolProp.CoolProp import PropsSI
from scipy.constants import bar, convert_temperature, gallon, hour, minute, psi
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.components import (
    Api526Orifice,
    CertifiedOrifice,
    CheckValve,
    ControlValve,
    EffectiveOrifice,
    FlowCoefficient,
    IsolationValve,
    Orifice,
    OrificeTaps,
    PumpControl,
    RatedFlowCoefficient,
    RatedPoint,
    ReliefValve,
)
from opensolve_pipe.models.project_library import ResistanceRef
from opensolve_pipe.models.pumps import PumpCurve
from tests.reference.derivations import G, area

# --- Pump curves -------------------------------------------------------------------------------


class CurveFit:
    """PCHIP through (x, y) with linear extension at the end-point slopes (design §2.2)."""

    def __init__(self, x: Sequence[float], y: Sequence[float]) -> None:
        self._pchip = PchipInterpolator(list(x), list(y))
        self._slope = self._pchip.derivative()
        self.x_min = float(x[0])
        self.x_max = float(x[-1])

    def value(self, x: float) -> float:
        if x < self.x_min or x > self.x_max:
            end = self.x_min if x < self.x_min else self.x_max
            return float(self._pchip(end)) + float(self._slope(end)) * (x - end)
        return float(self._pchip(x))

    def slope(self, x: float) -> float:
        return float(self._slope(min(max(x, self.x_min), self.x_max)))

    def contains(self, x: float) -> bool:
        return self.x_min <= x <= self.x_max


def head_fit(curve: PumpCurve) -> CurveFit:
    return CurveFit([p.flow for p in curve.points], [p.head for p in curve.points])


def npshr_fit(curve: PumpCurve) -> CurveFit:
    if curve.npshr_curve is None:
        raise ValueError(f"pump curve {curve.id} has no NPSHr curve")
    return CurveFit([p.flow for p in curve.npshr_curve], [p.npshr for p in curve.npshr_curve])


def pump_head(curve: PumpCurve, speed: float, q: float) -> float:
    """Total dynamic head (EGL rise) H(Q) = s² H₀(Q/s), m (affinity laws, design §2.2)."""
    return speed * speed * head_fit(curve).value(q / speed)


def shutoff_head(curve: PumpCurve, speed: float) -> float:
    """s² H₀(0): the largest EGL rise the pump holds against (design §5.1)."""
    return pump_head(curve, speed, 0.0)


def highest_head(curve: PumpCurve, speed: float) -> float:
    """s² H₀,max: the curve's highest head at speed s, m, over its flows from 0 to s × its last
    point (CLAUDE.md D9 as decided for METHOD_VERSION 1.6.5: a held pump's head stays within it).
    SciPy's PCHIP is monotone between consecutive data points (Fritsch and Carlson 1980: its slope
    is 0 at an interior point where the secants change sign or one is zero), and below a first
    point at Q > 0 the law is the straight start tangent, monotone too, so the highest value is
    at a data point or at Q = 0: s² max(H₀(0), max hᵢ) (the self-checks sample the law). Beyond
    the last point the straight end tangent is an extrapolation (PUMP_OUTSIDE_CURVE) and is not
    taken, as for CS-2's peak (TSD §12, Open item 3)."""
    fit = head_fit(curve)
    return speed * speed * max(fit.value(0.0), *(p.head for p in curve.points))


def pump_in_curve_range(curve: PumpCurve, speed: float, q: float) -> bool:
    """Whether Q/s lies inside the curve's flow range (PUMP_OUTSIDE_CURVE otherwise)."""
    return head_fit(curve).contains(q / speed)


def right_tangent(curve: PumpCurve) -> tuple[float, float, float]:
    """(x_e, h_e, m) of the straight extension beyond the last point: H₀(x) = h_e + m (x − x_e),
    x_e, h_e the last point and m the PCHIP's end-point slope (design §2.2)."""
    fit = head_fit(curve)
    last = curve.points[-1]
    return last.flow, last.head, fit.slope(last.flow)


def x_mono(curve: PumpCurve) -> float:
    """Where ψ(x) = 2H₀(x) − x H₀'(x) reaches 0 on the right tangent (proposal vfd-pump-modes.md
    §4.3), m³/s: there ψ = 2h_e + m (x − 2x_e), zero at x = 2x_e − 2h_e/m = 2(x_e + h_e/|m|)
    for m < 0 (twice the tangent's zero-head flow); for m ≥ 0 ψ only grows (∞)."""
    x_e, h_e, m = right_tangent(curve)
    return 2.0 * x_e - 2.0 * h_e / m if m < 0.0 else math.inf


def stable_min_speed(curve: PumpCurve, control: PumpControl, max_speed: float) -> float:
    """s_lo = max(s_min, Q_set/x_mono), at most s_max = max_speed (proposal §4.3): F(·, Q_set)
    rises strictly on [s_lo, s_max] (d/ds F = s ψ(Q_set/s) > 0 there), and falls on
    [s_min, s_lo] when s_lo > s_min, so F(s_lo, Q_set) is the lowest head the pump gives at
    Q_set on the stretch of its speed range where it can regulate. When Q_set/s_max is beyond
    x_mono, F falls on the whole range and s_lo = s_max: no head band is left for the active
    state (F(s_lo, Q_set) = F(s_max, Q_set)), and a speed above s_max is never used."""
    return min(max(control.min_speed, control.setpoint / x_mono(curve)), max_speed)


def npsh_required(curve: PumpCurve, speed: float, q: float) -> float:
    """NPSHr(Q) = s² NPSHr₀(Q/s), m; the derivations keep Q/s inside the NPSHr points."""
    fit = npshr_fit(curve)
    if not fit.contains(q / speed):
        raise ValueError("the reference cases keep the operating point inside the NPSHr curve")
    return speed * speed * fit.value(q / speed)


# --- Valves ------------------------------------------------------------------------------------

REFERENCE_WATER_TEMPERATURE = float(convert_temperature(60.0, "Fahrenheit", "Kelvin"))
"""60 °F in K: the water temperature fluids.fittings.Kv_to_K documents for the Cv/Kv
definitions ("Older versions specify the density should be found at 60 °F, which is used
here")."""
REFERENCE_WATER_PRESSURE = 703572.0
"""Pa; the pressure fluids.fittings.Kv_to_K's docstring states with that density
(ρ = 999.29744568 kg/m³ at T = 60° F, P = 703572 Pa, calculated with IAPWS-95)."""
REFERENCE_WATER_DENSITY = float(
    PropsSI("D", "T", REFERENCE_WATER_TEMPERATURE, "P", REFERENCE_WATER_PRESSURE, "Water")
)
"""Density of the reference water, from CoolProp's IAPWS-95 water at those conditions; a
self-check compares it with the value the fluids docstring prints."""

CV_FLOW = gallon / minute
"""Cv's flow unit: one US gallon per minute, m³/s (scipy.constants, exact definitions)."""
CV_PRESSURE_DROP = psi
"""Cv's pressure drop: 1 psi, Pa (scipy.constants, exact definition)."""
KV_FLOW = 1.0 / hour
"""Kv's flow unit: one m³ per hour, m³/s."""
KV_PRESSURE_DROP = bar
"""Kv's pressure drop: 1 bar = 1e5 Pa."""


def k_from_definition(q_ref: float, dp_ref: float, d: float) -> float:
    """K of a valve that passes q_ref of reference water at dp_ref, on inner diameter d.

    From ΔP = K ρ v²/2 with v = Q/A:  K = 2 ΔP A² / (ρ Q²).
    """
    return 2.0 * dp_ref * area(d) ** 2 / (REFERENCE_WATER_DENSITY * q_ref * q_ref)


def k_from_flow_coefficient(resistance: FlowCoefficient, d: float) -> float:
    """K on inner diameter d: K as entered; Cv (US gpm at 1 psi) and Kv (m³/h at 1 bar) from
    their definitions (design §12), Q_ref = coefficient × flow unit."""
    match resistance.kind:
        case "K":
            return resistance.value
        case "Cv":
            return k_from_definition(resistance.value * CV_FLOW, CV_PRESSURE_DROP, d)
        case "Kv":
            return k_from_definition(resistance.value * KV_FLOW, KV_PRESSURE_DROP, d)


# --- Equipment (proposal equipment-pressure-drop.md) -------------------------------------------

EquipmentRating = RatedPoint | RatedFlowCoefficient


def rated_reference(rating: EquipmentRating) -> tuple[float, float, float]:
    """(ΔP_ref Pa, Q_ref m³/s, ρ_ref kg/m³): the rated point a rating states. A rated point as
    entered; a Cv is 1 psi at Cv US gpm and a Kv 1 bar at Kv m³/h, of the reference water
    (CoolProp IAPWS-95 at 60 °F, 703572 Pa: the conditions fluids.fittings.Kv_to_K documents),
    their definitions (ISA-75.01.01; proposal §3.1)."""
    if isinstance(rating, RatedPoint):
        return rating.pressure_loss, rating.flow, rating.density
    match rating.kind:
        case "Cv":
            return CV_PRESSURE_DROP, rating.value * CV_FLOW, REFERENCE_WATER_DENSITY
        case "Kv":
            return KV_PRESSURE_DROP, rating.value * KV_FLOW, REFERENCE_WATER_DENSITY


def equipment_coefficient(rating: EquipmentRating, g: float = G) -> float:
    """c, s²/m⁵, of h = c Q|Q| (proposal decision 5): the rated head h_ref = ΔP_ref/(ρ_ref g)
    over Q_ref², so the loss is the rated head at the rated flow (h(Q_ref) = h_ref) and
    ρ g h = ΔP_ref (ρ/ρ_ref)(Q/Q_ref)² in pressure: the square law with density scaling of
    ISA-75.01.01-2007 eq. (1), the owner's "flow² and density"."""
    dp_ref, q_ref, rho_ref = rated_reference(rating)
    return dp_ref / (rho_ref * g) / (q_ref * q_ref)


def equipment_k(rating: EquipmentRating, d: float) -> float:
    """K of the element on a bore of inner diameter d, from ΔP = K ρ v²/2 at the rated point:
    K = 2 ΔP_ref A²/(ρ_ref Q_ref²) (2ΔP_r A²/(ρ_r Q_r²) for a rated point, decision 20's EPANET
    TCV setting); for a Cv or Kv the suite's own conversion ``k_from_flow_coefficient``, the
    isolation valves' path. K/(2 g A²) is ``equipment_coefficient`` on every bore."""
    if isinstance(rating, RatedPoint):
        return 2.0 * rating.pressure_loss * area(d) ** 2 / (rating.density * rating.flow**2)
    return k_from_flow_coefficient(rating, d)


def equipment_head(rating: EquipmentRating, q: float, g: float = G) -> float:
    """EGL(inlet) − EGL(outlet) = c Q|Q|, m, odd in Q (decision 6: reverse flow takes the same
    law)."""
    return equipment_coefficient(rating, g) * q * abs(q)


# --- Orifice plates (proposal orifice-plate.md) -------------------------------------------------

ISO_TAP_LENGTHS_D_AND_D_2 = (1.0, 0.47)
"""(L1, L2') of D and D/2 tappings, ISO 5167-2 (the fluids docstring: "L1 = 1, L2' = 0.47")."""
FLANGE_TAP_DISTANCE = 0.0254
"""m: flange tappings sit 25.4 mm from the plate's faces, L1 = L2' = 0.0254/D (fluids docstring);
corner tappings have L1 = L2' = 0."""
SMALL_PIPE_DIAMETER = 0.07112
"""m: eq. (4)'s small-pipe term applies below D = 71.12 mm (2.8 in), fluids docstring."""
ISO_RE_MIN = 5000.0
"""ISO 5167-2's lowest Reynolds number for 0.10 ≤ β ≤ 0.56 (corner, D and D/2 tappings) and its
floor for flange tappings (fluids docstring, citing ISO 5167-2:2003 and ASME MFC-3M-2004)."""
ISO_RE_BETA2 = 16000.0
"""Re_D ≥ 16000 β² for β ≥ 0.56, corner and D and D/2 tappings (fluids docstring)."""
ISO_RE_FLANGE = 170000.0
"""Re_D ≥ 170000 β² D (D in m), flange tappings (fluids docstring)."""
ISO_LIMITS = {
    "bore_min": 0.0125,
    "pipe_min": 0.05,
    "pipe_max": 1.0,
    "beta_min": 0.1,
    "beta_max": 0.75,
}
"""ISO 5167-2's geometric limits as the fluids docstring lists them (proposal decision 11): d ≥
12.5 mm, 50 mm ≤ D ≤ 1 m, 0.1 ≤ β ≤ 0.75."""


def orifice_tap_lengths(taps: OrificeTaps, d_pipe: float) -> tuple[float, float]:
    """(L1, L2') of a tap set on a pipe of inner diameter D (ISO 5167-2 via the fluids
    docstring)."""
    match taps:
        case "corner":
            return 0.0, 0.0
        case "flange":
            return FLANGE_TAP_DISTANCE / d_pipe, FLANGE_TAP_DISTANCE / d_pipe
        case "d_and_d_2":
            return ISO_TAP_LENGTHS_D_AND_D_2


def one_minus_beta4(d_pipe: float, d_bore: float) -> float:
    """1 − β⁴ = (1 − β)(1 + β)(1 + β²) with 1 − β = (D − d)/D, free of cancellation as β → 1
    (proposal §1.1)."""
    beta = d_bore / d_pipe
    return (d_pipe - d_bore) / d_pipe * (1.0 + beta) * (1.0 + beta * beta)


@dataclass(frozen=True)
class RhgTerms:
    """The terms of ISO 5167-2:2003 eq. (4) (Reader-Harris/Gallagher), each as written:

    C = C∞ + slope + upstream + downstream + small
    C∞        = 0.5961 + 0.0261 β² − 0.216 β⁸
    slope     = 0.000521 (10⁶ β/Re)^0.7 + (0.0188 + 0.0063 A) β^3.5 (10⁶/Re)^0.3
    upstream  = (0.043 + 0.080 e^(−10 L1) − 0.123 e^(−7 L1)) (1 − 0.11 A) β⁴/(1 − β⁴)
    downstream = −0.031 (M2' − 0.8 M2'^1.1) β^1.3,   M2' = 2 L2'/(1 − β)
    small     = 0.011 (0.75 − β)(2.8 − D/0.0254)  for D < 71.12 mm, else 0
    A         = (19000 β/Re)^0.8
    """

    c_inf: float
    slope: float
    upstream: float
    downstream: float
    small: float

    @property
    def total(self) -> float:
        return self.c_inf + self.slope + self.upstream + self.downstream + self.small


def rhg_terms(d_pipe: float, d_bore: float, re: float, taps: OrificeTaps) -> RhgTerms:
    """Eq. (4)'s terms at Re_D = re (> 0) for a tap set (``RhgTerms``)."""
    if not re > 0.0:
        raise ValueError("eq. (4) needs Re_D > 0")
    beta = d_bore / d_pipe
    l1, l2 = orifice_tap_lengths(taps, d_pipe)
    a = (19000.0 * beta / re) ** 0.8
    m2 = 2.0 * l2 / ((d_pipe - d_bore) / d_pipe)
    b4 = beta**4
    return RhgTerms(
        c_inf=0.5961 + 0.0261 * beta**2 - 0.216 * beta**8,
        slope=0.000521 * (1.0e6 * beta / re) ** 0.7
        + (0.0188 + 0.0063 * a) * beta**3.5 * (1.0e6 / re) ** 0.3,
        upstream=(0.043 + 0.080 * math.exp(-10.0 * l1) - 0.123 * math.exp(-7.0 * l1))
        * (1.0 - 0.11 * a)
        * b4
        / one_minus_beta4(d_pipe, d_bore),
        downstream=-0.031 * (m2 - 0.8 * m2**1.1) * beta**1.3,
        small=(
            0.011 * (0.75 - beta) * (2.8 - d_pipe / FLANGE_TAP_DISTANCE)
            if d_pipe < SMALL_PIPE_DIAMETER
            else 0.0
        ),
    )


def orifice_c(d_pipe: float, d_bore: float, re: float, taps: OrificeTaps) -> float:
    """ISO 5167-2's discharge coefficient C (eq. 4) at Re_D = re for a tap set."""
    return rhg_terms(d_pipe, d_bore, re, taps).total


def orifice_re_lo(taps: OrificeTaps, beta: float, d_pipe: float) -> float:
    """ISO's lowest Reynolds number of eq. (4), made continuous at β 0.56 (proposal decision 7):
    max(5000, 16000 β²) for corner and D and D/2 tappings, max(5000, 170000 β² D) for flange
    tappings (D in m)."""
    if taps == "flange":
        return max(ISO_RE_MIN, ISO_RE_FLANGE * beta * beta * d_pipe)
    return max(ISO_RE_MIN, ISO_RE_BETA2 * beta * beta)


def orifice_k(d_pipe: float, d_bore: float, c: float) -> float:
    """K on the inlet pipe's velocity of the pressure-loss relation with discharge coefficient C:
    K = (S/(Cβ²) − 1)², S = √(1 − β⁴(1 − C²)) (the fluids ``discharge_coefficient_to_K``
    docstring), written as K = u², u = (1 − β⁴)/(Cβ²(S + Cβ²)) (multiply S/(Cβ²) − 1 by
    (S + Cβ²)/(S + Cβ²): S² − C²β⁴ = 1 − β⁴), with 1 − β⁴ from ``one_minus_beta4``."""
    beta = d_bore / d_pipe
    b2 = beta * beta
    s = math.sqrt(1.0 - b2 * b2 * (1.0 - c * c))
    u = one_minus_beta4(d_pipe, d_bore) / (c * b2 * (s + c * b2))
    return u * u


def orifice_c_from_k(d_pipe: float, d_bore: float, k: float) -> float:
    """The C whose K is k (the inverse of ``orifice_k``): from √K = S/(Cβ²) − 1, S = (1 + √K)Cβ²,
    S² = 1 − β⁴ + β⁴C² gives C² ((1 + √K)² − 1) β⁴ = 1 − β⁴, C = √((1 − β⁴)/(β⁴((1 + √K)² − 1))),
    the root fluids' ``K_to_discharge_coefficient`` prints (its (2√K + K) is (1 + √K)² − 1)."""
    beta = d_bore / d_pipe
    root = math.sqrt(k)
    return math.sqrt(one_minus_beta4(d_pipe, d_bore) / (beta**4 * (2.0 * root + k)))


def borda_carnot_k(d_pipe: float, d_bore: float) -> float:
    """K at C = 1 on the inlet velocity: the sudden expansion from the bore, (1/β² − 1)², which
    the pressure-loss relation gives at μ = 1 (proposal decision 17; Borda–Carnot)."""
    beta = d_bore / d_pipe
    return (1.0 / (beta * beta) - 1.0) ** 2


CoefficientSource = Literal["iso_5167_2", "entered"]


@dataclass(frozen=True)
class OrificeLaw:
    """The plate's law at its inlet pipe's bore D and the case fluid (proposal §1.1):

    h(Q) = EGL_in − EGL_out = K(C_L) v|v|/(2g),   v = Q/(πD²/4)
    Re_D = 4ρ|Q|/(πDμ),  Re_eff = max(Re_D, Re_lo(D and D/2, β))
    C_L  = C_ISO(D and D/2, Re_eff)                        ISO's C (no entered C)
         = C_e · C_ISO(D and D/2, Re_eff)/C_ISO(taps, Re_eff)  an entered C, corner or flange
         = C_e                                             an entered C, no taps or D and D/2
    C_M  = C_ISO(taps, max(Re_D, Re_lo(taps, β)))  or C_e  (null without taps)
    Δp   = (1 − β⁴)/(C_M² β⁴) ρ v|v|/2                     the reading (ISO eq. 1, ε = 1)
    Δp_vc = (1 − β⁴)/(C_L² β⁴) ρ v²/2                     upstream port to the vena contracta
    """

    d_pipe: float
    d_bore: float
    density: float
    viscosity: float
    entered: float | None = None
    taps: OrificeTaps | None = None

    @property
    def beta(self) -> float:
        return self.d_bore / self.d_pipe

    @property
    def area(self) -> float:
        return area(self.d_pipe)

    def velocity(self, q: float) -> float:
        return q / self.area

    def reynolds(self, q: float) -> float:
        return 4.0 * self.density * abs(q) / (math.pi * self.d_pipe * self.viscosity)

    @property
    def re_lo_loss(self) -> float:
        return orifice_re_lo("d_and_d_2", self.beta, self.d_pipe)

    @property
    def moved(self) -> bool:
        """An entered C at corner or flange taps, moved to D and D/2 tappings (decision 13)."""
        return self.entered is not None and self.taps in ("corner", "flange")

    @property
    def uses_eq4(self) -> bool:
        """Eq. (4) is used: ISO's C, or the move of an entered C (decision 11)."""
        return self.entered is None or self.moved

    @property
    def source(self) -> CoefficientSource:
        return "iso_5167_2" if self.entered is None else "entered"

    def re_eff(self, q: float) -> float:
        return max(self.reynolds(q), self.re_lo_loss)

    def coefficient_reynolds(self, q: float) -> float | None:
        """The Re at which eq. (4) is evaluated for C_L or the move; None without eq. (4)."""
        return self.re_eff(q) if self.uses_eq4 else None

    def ratio(self, q: float) -> float | None:
        """r = C_ISO(D and D/2, Re_eff)/C_ISO(taps, Re_eff) of a moved C; None otherwise."""
        if not self.moved:
            return None
        assert self.taps is not None
        re = self.re_eff(q)
        return orifice_c(self.d_pipe, self.d_bore, re, "d_and_d_2") / orifice_c(
            self.d_pipe, self.d_bore, re, self.taps
        )

    def c_loss(self, q: float) -> float:
        if self.entered is None:
            return orifice_c(self.d_pipe, self.d_bore, self.re_eff(q), "d_and_d_2")
        r = self.ratio(q)
        return self.entered if r is None else self.entered * r

    def c_meter(self, q: float) -> float | None:
        if self.taps is None:
            return None
        if self.entered is not None:
            return self.entered
        re = max(self.reynolds(q), orifice_re_lo(self.taps, self.beta, self.d_pipe))
        return orifice_c(self.d_pipe, self.d_bore, re, self.taps)

    def k(self, q: float) -> float:
        return orifice_k(self.d_pipe, self.d_bore, self.c_loss(q))

    def head(self, q: float, g: float = G) -> float:
        """EGL(inlet) − EGL(outlet), m, odd in Q (decision 10: reverse flow takes K(|Q|))."""
        v = self.velocity(q)
        return self.k(q) * v * abs(v) / (2.0 * g)

    def differential(self, q: float) -> float | None:
        """The reading between the plate's taps, Pa, signed as the flow; None without taps."""
        c_m = self.c_meter(q)
        if c_m is None:
            return None
        v = self.velocity(q)
        b4 = self.beta**4
        return (
            one_minus_beta4(self.d_pipe, self.d_bore)
            / (c_m * c_m * b4)
            * (self.density * v * abs(v) / 2.0)
        )

    def vena_contracta_drop(self, q: float) -> float:
        """(1 − β⁴)/(C_L² β⁴) ρ v²/2, Pa: the static pressure fall from the port the flow enters
        to the vena contracta, at one elevation (decision 15)."""
        c = self.c_loss(q)
        v = self.velocity(q)
        b4 = self.beta**4
        return (
            one_minus_beta4(self.d_pipe, self.d_bore) / (c * c * b4) * (self.density * v * v / 2.0)
        )


def orifice_law(component: Orifice, d_pipe: float, density: float, viscosity: float) -> OrificeLaw:
    """The law of an orifice component on its inlet pipe's bore D in the case fluid."""
    return OrificeLaw(
        d_pipe,
        component.bore_diameter,
        density,
        viscosity,
        component.discharge_coefficient,
        component.taps,
    )


def orifice_flow_at_head(law: OrificeLaw, dh: float, g: float = G) -> float:
    """The flow Q > 0 whose plate loss is dh > 0 (h(Q) increases strictly, proposal §3.1):
    brentq on the law alone."""
    if not dh > 0.0:
        raise ValueError("the plate's head must be positive")
    hi = 1.0e-6
    while law.head(hi, g) < dh:
        hi *= 2.0
    root: float = brentq(
        lambda q: law.head(q, g) - dh, 0.0, hi, xtol=1.0e-18, rtol=1.0e-15, maxiter=500
    )
    return root


GPV_POINTS = 201
"""Points of an EPANET GPV head-loss curve standing for a plate (proposal decision 23)."""


def gpv_curve(law: OrificeLaw, span: float, g: float = G) -> list[tuple[float, float]]:
    """(Q, h(Q)) at GPV_POINTS evenly spaced flows on [0, span], SI: the plate's own law
    tabulated for an EPANET GPV (decision 23); EPANET interpolates it linearly and uses it for
    either flow direction."""
    n = GPV_POINTS - 1
    return [(span * i / n, law.head(span * i / n, g)) for i in range(GPV_POINTS)]


# --- Pressure relief valves (proposal pressure-relief-valve.md) ----------------------------------

API520_EFFECTIVE_KD = float(
    inspect.signature(fluids.safety_valve.API520_A_l).parameters["Kd"].default
)
"""API 520's effective coefficient of discharge for preliminary liquid sizing, 0.65: the default
of fluids' ``API520_A_l`` ("0.65 normally"; proposal decision 7)."""
API526_AREAS: dict[str, float] = dict(
    zip(fluids.safety_valve.API526_letters, fluids.safety_valve.API526_A, strict=True)
)
"""m²: API 526's effective orifice area of each letter D to T (fluids' ``API526_letters`` and
``API526_A``, the in² table × 0.0254²)."""
ASME_OVERPRESSURE = 0.10
"""ASME VIII's liquid certification overpressure, a fraction of the set ("the steam, gas, or
liquid capacity tests are performed with 10% or 3 psi overpressure", Pentair TP-V300 ch. 3, as
the proposal quotes it, decision 6)."""
ASME_OVERPRESSURE_FLOOR = 3.0 * psi
"""Pa: its 3 psi floor (scipy.constants.psi, exact): 20,684.27 Pa."""
ASME_MINIMUM_SET = 15.0 * psi
"""Pa: ASME VIII's scope ("outside of the scope of ASME (below 15 psig)", Pentair ch. 5):
103,421.36 Pa. Below it ASME's overpressure is not cited (decision 6: refused)."""


def asme_overpressure(set_pressure: float) -> float:
    """ASME's default overpressure on the set difference Δp_s: max(10 %, 3 psi/Δp_s) (decision
    6), defined for Δp_s ≥ 15 psi only (in [0.1, 0.2] there)."""
    if not set_pressure >= ASME_MINIMUM_SET:
        raise ValueError("ASME's overpressure is not cited below a 15 psi set (decision 6)")
    return max(ASME_OVERPRESSURE, ASME_OVERPRESSURE_FLOOR / set_pressure)


ReliefCapacity = Api526Orifice | EffectiveOrifice | CertifiedOrifice
OverpressureSource = Literal["asme_default", "user"]


@dataclass(frozen=True)
class ReliefCapacityValues:
    """A capacity as the law uses it: its area A, m², its coefficient Kd and its overpressure."""

    area: float
    kd: float
    overpressure: float
    source: OverpressureSource


def relief_capacity(capacity: ReliefCapacity, set_pressure: float) -> ReliefCapacityValues:
    """(A, Kd, op) of a capacity (decision 7): an API 526 letter is its effective area, an
    effective area as entered, each with API 520's Kd 0.65 and ASME's overpressure; a certified
    capacity its actual area and rated coefficient, with its overpressure or ASME's."""
    if isinstance(capacity, Api526Orifice):
        area_, kd = API526_AREAS[capacity.letter], API520_EFFECTIVE_KD
    elif isinstance(capacity, EffectiveOrifice):
        area_, kd = capacity.area, API520_EFFECTIVE_KD
    else:
        area_, kd = capacity.area, capacity.discharge_coefficient
        if capacity.overpressure is not None:
            return ReliefCapacityValues(area_, kd, capacity.overpressure, "user")
    return ReliefCapacityValues(area_, kd, asme_overpressure(set_pressure), "asme_default")


def covering_letter(area_: float) -> str | None:
    """The smallest API 526 letter whose effective area is at least ``area_`` (the self-checks
    compare fluids' ``API520_round_size``); None above T's."""
    return next((letter for letter, a in API526_AREAS.items() if a >= area_), None)


ReliefState = Literal["closed", "partial_lift", "full_lift"]


@dataclass(frozen=True)
class ReliefLaw:
    """A conventional spring-loaded relief valve's law in the case fluid (proposal §1.1):

    Δp_t = ρg(h − dz),  h = EGL_in − EGL_out,  dz = z_in − z_out
    x    = clip((Δp_t − Δp_s)/(Δp_f − Δp_s), 0, 1),  Δp_f = Δp_s(1 + op)
    Q    = x·C·√(2Δp_t/ρ),  C = Kd·A

    For Q ≥ 0: h(Q) = h_set + (Δp_t(Q) − Δp_s)/(ρg), h_set = Δp_s/(ρg) + dz, with Δp_t(Q) from
    the band cubic below Q_f = C√(2Δp_f/ρ) and Δp_t = ρQ²/(2C²) from Q_f on; for Q < 0 the odd
    extension about h_set (decision 12: the status rule closes it on reverse flow first)."""

    density: float
    area: float
    kd: float
    set_pressure: float
    overpressure: float
    dz: float = 0.0
    """m: z_in − z_out, the ports' elevation difference."""

    @property
    def c(self) -> float:
        """C = Kd·A, m²."""
        return self.kd * self.area

    @property
    def full_lift_pressure(self) -> float:
        """Δp_f = Δp_s(1 + op), Pa."""
        return self.set_pressure * (1.0 + self.overpressure)

    @property
    def q_full(self) -> float:
        """Q_f = C√(2Δp_f/ρ): API 520's capacity at full lift in the case fluid, m³/s."""
        return self.c * math.sqrt(2.0 * self.full_lift_pressure / self.density)

    @property
    def r(self) -> float:
        """R = (Δp_f − Δp_s)/(C√(2/ρ)) = Δp_s·op/(C√(2/ρ)), Pa^(3/2)·s/m³ (Δp_f − Δp_s written
        as Δp_s·op, without the subtraction)."""
        return self.set_pressure * self.overpressure / (self.c * math.sqrt(2.0 / self.density))

    def h_set(self, g: float = G) -> float:
        """The EGL drop at which it starts to open, m: Δp_s/(ρg) + z_in − z_out (decision 10)."""
        return self.set_pressure / (self.density * g) + self.dz

    def band_root(self, q: float) -> float:
        """u = √Δp_t on the band, 0 ≤ q ≤ Q_f: the largest real root of u³ − Δp_s u − R q = 0.

        With u = 2a·w, a = √(Δp_s/3), the cubic is Chebyshev's 4w³ − 3w = k, k = R q/(2a³) ≥ 0:
        for k ≤ 1 (27R²q² ≤ 4Δp_s³, three real roots) the largest is w = cos(arccos(k)/3), and
        for k > 1 (one real root) w = cosh(arccosh(k)/3), from cos 3φ = 4cos³φ − 3cos φ and
        cosh 3φ = 4cosh³φ − 3cosh φ. At q = 0, w = cos(π/6) = √3/2 and u = √Δp_s."""
        if not 0.0 <= q <= self.q_full:
            raise ValueError("the band root is for 0 <= q <= Q_f")
        a = math.sqrt(self.set_pressure / 3.0)
        k = self.r * q / (2.0 * a * a * a)
        w = math.cos(math.acos(k) / 3.0) if k <= 1.0 else math.cosh(math.acosh(k) / 3.0)
        return 2.0 * a * w

    def excess(self, q: float) -> float:
        """Δp_t − Δp_s at a flow q ≥ 0, Pa: R q/u on the band (from u(u² − Δp_s) = R q, without
        the cancellation of u² − Δp_s, decision 13), ρq²/(2C²) − Δp_s from Q_f on."""
        if q < 0.0:
            raise ValueError("the law is written for q >= 0")
        if q >= self.q_full:
            return self.density * q * q / (2.0 * self.c * self.c) - self.set_pressure
        if q == 0.0:
            return 0.0
        return self.r * q / self.band_root(q)

    def total_pressure_difference(self, q: float) -> float:
        """Δp_t(q), Pa, for q ≥ 0."""
        return self.set_pressure + self.excess(q)

    def head(self, q: float, g: float = G) -> float:
        """EGL_in − EGL_out, m: h_set + (Δp_t(|q|) − Δp_s)/(ρg), odd about h_set."""
        rise = self.excess(abs(q)) / (self.density * g)
        return self.h_set(g) + (rise if q >= 0.0 else -rise)

    def flow_at(self, dp_t: float) -> float:
        """The forward law as API 520 and the proposal write it: Q = x·C·√(2Δp_t/ρ), x the
        clipped linear lift (Δp_t ≥ 0)."""
        x = min(
            max((dp_t - self.set_pressure) / (self.full_lift_pressure - self.set_pressure), 0.0),
            1.0,
        )
        return x * self.c * math.sqrt(2.0 * dp_t / self.density)

    def lift(self, q: float) -> float:
        """x = Q/(C√(2Δp_t/ρ)) at the flow's own Δp_t (decision 13, no cancellation)."""
        if q <= 0.0:
            return 0.0
        return q / (self.c * math.sqrt(2.0 * self.total_pressure_difference(q) / self.density))

    def state(self, q: float) -> ReliefState:
        if q <= 0.0:
            return "closed"
        return "full_lift" if q >= self.q_full else "partial_lift"

    def reynolds(self, q: float, viscosity: float) -> float | None:
        """API 520's Reynolds number on the orifice, ρ(Q/A)√(4A/π)/μ, A the capacity's area;
        None at zero flow (proposal §2.2)."""
        if q == 0.0:
            return None
        return (
            self.density * (abs(q) / self.area) * math.sqrt(4.0 * self.area / math.pi) / viscosity
        )


def relief_law(component: ReliefValve, density: float) -> ReliefLaw:
    """The law of a relief valve in a fluid of this density, its ports at their elevations."""
    values = relief_capacity(component.capacity, component.set_pressure)
    z = {p.id: component.elevation if p.elevation is None else p.elevation for p in component.ports}
    return ReliefLaw(
        density,
        values.area,
        values.kd,
        component.set_pressure,
        values.overpressure,
        z["inlet"] - z["outlet"],
    )


def relief_flow_at_head(law: ReliefLaw, dh: float, g: float = G) -> float:
    """The flow Q ≥ 0 whose EGL drop is dh (h(Q) increases strictly from h_set, proposal §3.1):
    0 at or below h_set, else brentq on the law alone."""
    if dh <= law.h_set(g):
        return 0.0
    hi = 1.0e-6
    while law.head(hi, g) < dh:
        hi *= 2.0
    root: float = brentq(
        lambda q: law.head(q, g) - dh, 0.0, hi, xtol=1.0e-18, rtol=4.0 * 2.0**-52, maxiter=500
    )
    return root


def relief_gpv_curve(law: ReliefLaw, span: float, g: float = G) -> list[tuple[float, float]]:
    """(Q, h(Q)) for the EPANET GPV standing for a relief valve (decision 24): the law at
    GPV_POINTS evenly spaced flows on [0, span] (from h_set at Q = 0) and at Q_f, where the
    slope steps up, in increasing flow."""
    n = GPV_POINTS - 1
    flows = sorted({span * i / n for i in range(GPV_POINTS)} | {law.q_full})
    if not law.q_full < span:
        raise ValueError("the GPV span must lie beyond full lift")
    return [(q, law.head(q, g)) for q in flows]


def relief_state_problem(
    valve: ReliefValve, state: str, q: float, h_in: float, h_out: float, rho: float, margin: float
) -> str | None:
    """None when ``state`` ('open' or 'closed') is what EPANET 2.2's cvstatus with cracking
    head h_set selects at flow q and port EGLs (decision 10), each inequality cleared by
    ``margin`` (m; −HTOL reproduces the rule exactly): open needs Q > Qtol and
    EGL_in − EGL_out − h_set ≥ margin; closed needs Q = 0 and h_set − (EGL_in − EGL_out) ≥
    margin (a valve within Htol of its set stays as it was, and it starts closed, decision 11).
    A locked-closed valve is closed. A side without a head (NaN: a closed-off side, decision 16)
    has a free level, so a closed valve there satisfies the rule at every level that keeps it
    closed (the closed-off constraint H_in − H_out ≤ h_set + Htol, proposal §3.4)."""
    if valve.status == "locked_closed":
        return None if state == "closed" and q == 0.0 else f"a locked-closed valve is not {state}"
    h_set = relief_law(valve, rho).h_set()
    dh = h_in - h_out
    if state == "closed" and math.isnan(dh):
        return None if q == 0.0 else "a valve with a closed-off side carries no flow"
    if state == "open":
        return None if q > QTOL and dh - h_set >= margin else "is not clearly open"
    if state == "closed":
        return None if q == 0.0 and h_set - dh >= margin else "is not clearly closed"
    return f"a relief valve cannot be {state}"


ValveType = Literal[
    "gate", "ball", "butterfly", "globe", "check", "stop_check", "prv", "psv", "fcv"
]


def default_valve_k(valve_type: ValveType, d: float) -> float:
    """Full-bore, fully open K at inner diameter d when no resistance is given (design §2.3):
    ``K_gate_valve_Crane(D, D, 0)``, ``K_ball_valve_Crane(D, D, 0)``,
    ``K_globe_valve_Crane(D, D)``, ``K_butterfly_valve_Crane(D, style=0)`` (centric),
    ``K_swing_check_valve_Crane(D)`` (library default angled=True) and
    ``K_globe_stop_check_valve_Crane(D, D, style=0)`` (Crane TP-410 2009 via fluids 1.3.1).
    PRV, PSV and FCV default to an ideal valve, K = 0 when fully open."""
    ff = fluids.fittings
    match valve_type:
        case "gate":
            return float(ff.K_gate_valve_Crane(D1=d, D2=d, angle=0.0))
        case "ball":
            return float(ff.K_ball_valve_Crane(D1=d, D2=d, angle=0.0))
        case "globe":
            return float(ff.K_globe_valve_Crane(D1=d, D2=d))
        case "butterfly":
            return float(ff.K_butterfly_valve_Crane(D=d, style=0))
        case "check":
            return float(ff.K_swing_check_valve_Crane(D=d))
        case "stop_check":
            return float(ff.K_globe_stop_check_valve_Crane(D1=d, D2=d, style=0))
        case "prv" | "psv" | "fcv":
            return 0.0


def valve_k(
    valve_type: ValveType, resistance: FlowCoefficient | ResistanceRef | None, d: float
) -> float:
    """K of a fully open valve at its reference (inlet pipe) diameter d. The resistance is the
    valve's own, as entered: these laws never read a project library entry (CLAUDE.md D22),
    whose cases derive a reference's K themselves (``derivations_project_library``)."""
    if isinstance(resistance, ResistanceRef):
        raise TypeError(
            "valve_k takes a resistance as entered, not a project library reference "
            f"({resistance.id}): resolve the entry first"
        )
    if resistance is not None:
        return k_from_flow_coefficient(resistance, d)
    return default_valve_k(valve_type, d)


def valve_loss(k: float, q: float, d: float, g: float = G) -> float:
    """Open-valve law K Q|Q|/(2 g A²), signed like Q (design §2.3)."""
    return k * q * abs(q) / (2.0 * g * area(d) ** 2)


def setpoint_head(z: float, p_set: float, rho: float, q: float, d: float) -> float:
    """EGL that puts static gauge pressure p_set at a port of elevation z whose connected pipe
    has inner diameter d and carries q (design §5.3): h = z + p/(ρg) + v²/(2g). Always our g:
    this converts the user's pressure, it is not part of the hydraulic model compared."""
    v = q / area(d)
    return z + p_set / (rho * G) + v * v / (2.0 * G)


@dataclass(frozen=True)
class ClosedAlternative:
    """What the reference establishes, on its own laws, about a running fixed-speed pump's
    closed state: the pump closed and every other element in its reported status, solved
    (CLAUDE.md D9 as decided for METHOD_VERSION 1.6.5: the state a held pump is tested against;
    ``network_check.closed_alternative`` solves it, a derivation may write it out)."""

    lift: float
    """EGL(discharge) − EGL(suction) there at zero flow, m; NaN where a side has no head."""
    changes: tuple[str, ...] = ()
    """The other elements whose own status rule moves them from their reported status there
    (the transitions ``one_way_move`` … ``controlled_pump_move``, each move clear by |margin|)."""


def in_held_band(curve: PumpCurve, speed: float, q: float, lift: float, margin: float) -> bool:
    """Whether a running fixed-speed pump lies where 1.6.5 may hold it (CLAUDE.md D9), each
    inequality cleared by ``margin`` (m; −HTOL: the rule exactly): forward flow Q > 0, a lift
    EPANET 2.2's pumpstatus closes, lift − s²H₀(0) ≥ margin (at −HTOL, with the running test
    failed, lift > s²H₀(0) + Htol), and a lift within the curve's highest point,
    s²H₀,max − lift ≥ margin (``highest_head``)."""
    return (
        q > 0.0
        and lift - shutoff_head(curve, speed) >= margin
        and highest_head(curve, speed) - lift >= margin
    )


def closed_state_changes(
    curve: PumpCurve, speed: float, closed: ClosedAlternative, margin: float
) -> bool:
    """Whether a pump's closed state is shown not to hold: a status rule there clearly selects
    another status, against a tolerance |margin| in the closed state's favour. Its own rule
    re-opens it, s²H₀(0) − lift > |margin| (the 'no_flow' test of ``pump_state_problem`` fails
    at margin −|margin|; a NaN lift shows nothing), or another element's rule moves it from
    its status (``closed.changes``: its transition, with every inequality that moves it clear
    by |margin|). At margin −HTOL a closed lift within Htol of s²H₀(0) shows nothing: the
    'no_flow' test accepts it."""
    reopens = shutoff_head(curve, speed) - closed.lift > abs(margin)
    return reopens or bool(closed.changes)


def held_running_problem(
    curve: PumpCurve,
    speed: float,
    q: float,
    lift: float,
    margin: float,
    closed: ClosedAlternative | None,
) -> str | None:
    """None when a running fixed-speed pump that EPANET 2.2's pumpstatus would close (lift
    above s²H₀(0) − margin) is one 1.6.5 holds running (CLAUDE.md D9): ``in_held_band`` (Q > 0,
    lift − s²H₀(0) ≥ margin, s²H₀,max − lift ≥ margin), and its closed state, solved with every
    other element in its status, is shown not to hold (``closed_state_changes``): then the pump
    has no state consistent with the rule, since open it closes and closed some rule moves.
    Without ``closed`` nothing is shown, and the pump is not clearly running, as before 1.6.5."""
    shutoff, top = shutoff_head(curve, speed), highest_head(curve, speed)
    if not in_held_band(curve, speed, q, lift, margin):
        return "is not clearly running"
    if closed is None:
        return (
            f"is not clearly running (lift {lift} m above s²H₀(0) {shutoff} m, within "
            f"s²H₀,max {top} m: its closed state is not given)"
        )
    if not closed_state_changes(curve, speed, closed, margin):
        return (
            f"is not clearly running (lift {lift} m above s²H₀(0) {shutoff} m, within "
            f"s²H₀,max {top} m: closed, lift {closed.lift} m, no status rule moves)"
        )
    return None


def pump_state_problem(
    status: Literal["on", "off"],
    curve: PumpCurve,
    speed: float,
    state: str,
    q: float,
    lift: float,
    margin: float,
    closed: ClosedAlternative | None = None,
) -> str | None:
    """None when ``state`` ('running', 'no_flow', 'off') is the pump status design §5.1 selects
    at flow q and EGL rise lift = EGL(discharge) − EGL(suction), inequalities cleared by
    ``margin`` (m; −HTOL reproduces the rules exactly); otherwise what is wrong.

    EPANET 2.2 pumpstatus on the EGL (TSD §5.4), S = s²H₀(0): running needs Q > 0 and
    S − lift ≥ margin; no_flow needs Q = 0 and lift − S ≥ margin. A fixed-speed pump with no
    state consistent with it is held running from METHOD_VERSION 1.6.5 (CLAUDE.md D9): a
    running pump that fails the running test is accepted only by ``held_running_problem``,
    which needs its head within s²H₀,max and ``closed``, the reference's own closed state, to
    show the closed state does not hold. Speed-controlled pumps are never held
    (``controlled_pump_state_problem`` is unchanged)."""
    if status == "off":
        return None if state == "off" and q == 0.0 else "a pump that is off is closed"
    shutoff = shutoff_head(curve, speed)
    if state == "running" and q == 0.0:
        # A pump whose discharge has no way out (a dead end behind a closed relief valve,
        # pressure-relief-valve.md decision 11, C7): open at zero flow, it holds its shutoff
        # head exactly (EPANET 2.2 pumpstatus keeps it open: the lift does not exceed s² H₀(0)).
        dead_end = abs(lift - shutoff) <= 1.0e-9 * max(1.0, shutoff)
        return None if dead_end else "is not clearly running"
    if state == "running":
        if q > 0.0 and shutoff - lift >= margin:
            return None
        return held_running_problem(curve, speed, q, lift, margin, closed)
    if state == "no_flow":
        return None if q == 0.0 and lift - shutoff >= margin else "is not clearly at no flow"
    return f"a pump that is on cannot be {state}"


ControlState = Literal["active", "max_speed", "min_speed", "no_flow", "off"]
CONTROL_STATUS: dict[str, Literal["running", "no_flow", "off"]] = {
    "active": "running",
    "max_speed": "running",
    "min_speed": "running",
    "no_flow": "no_flow",
    "off": "off",
}
"""PumpResult.status of each control state (proposal vfd-pump-modes.md §2.4)."""


def controlled_pump_state_problem(
    status: Literal["on", "off"],
    curve: PumpCurve,
    control: PumpControl,
    max_speed: float,
    state: str,
    q: float,
    lift: float,
    margin: float,
    q_rel_tol: float = 1.0e-12,
    q_abs_tol: float = 0.0,
) -> str | None:
    """None when ``state`` is the control state the rules of proposal vfd-pump-modes.md §4.5
    select for a flow-controlled pump (CLAUDE.md D11) at flow q and EGL rise lift, every
    inequality cleared by ``margin`` (m; −HTOL reproduces the rules exactly); otherwise what is
    wrong. F(s, Q) = s² H₀(Q/s) (``pump_head``), s_max = max_speed (the pump's ``speed``),
    s_min = control.min_speed, Q_set = control.setpoint, S = F(s, 0), s_lo =
    ``stable_min_speed`` (proposal §4.3):

    - off (status 'off'): closed, Q = 0, the control not applied;
    - active: Q = Q_set (within q_rel_tol · Q_set + q_abs_tol) and F(s_lo, Q_set) ≤ lift ≤
      F(s_max, Q_set) (rules A1, A2 fail; A2 tests the lowest head reachable on the stable
      bracket [s_lo, s_max], which is F(s_min, Q_set) whenever s_lo = s_min);
    - max_speed: the fixed-speed pump at s_max with Q < Q_set (X1 fails), running by the v1
      rule lift ≤ S_max (X2); the flow margin is taken along the curve, F(s_max, Q) −
      F(s_max, Q_set) ≥ margin. Q = 0 is a pump whose discharge has no flow path (a dead
      end, rule A0): it holds lift = S_max at zero flow, as a fixed-speed pump at s_max does;
    - min_speed: the fixed-speed pump at s_min with Q > Q_set (N1 fails), F(s_min, Q_set) −
      F(s_min, Q) ≥ margin, and running by the v1 rule at s_min, lift ≤ S_min (N2);
    - no_flow: Q = 0 and lift − S_max ≥ margin (C1 keeps it closed).
    """
    if status == "off":
        return None if state == "off" and q == 0.0 else "a pump that is off is closed"
    s_min, q_set = control.min_speed, control.setpoint
    if state == "active":
        s_lo = stable_min_speed(curve, control, max_speed)
        f_lo, f_max = pump_head(curve, s_lo, q_set), pump_head(curve, max_speed, q_set)
        ok = (
            abs(q - q_set) <= q_rel_tol * q_set + q_abs_tol
            and lift - f_lo >= margin
            and f_max - lift >= margin
        )
    elif state == "max_speed":
        shutoff = shutoff_head(curve, max_speed)
        if q == 0.0:
            ok = abs(lift - shutoff) <= 1.0e-9 * max(1.0, shutoff)
        else:
            ok = (
                0.0 < q < q_set
                and pump_head(curve, max_speed, q) - pump_head(curve, max_speed, q_set) >= margin
                and shutoff - lift >= margin
            )
    elif state == "min_speed":
        ok = (
            q > q_set
            and pump_head(curve, s_min, q_set) - pump_head(curve, s_min, q) >= margin
            and shutoff_head(curve, s_min) - lift >= margin
        )
    elif state == "no_flow":
        ok = q == 0.0 and lift - shutoff_head(curve, max_speed) >= margin
    else:
        return f"a pump that is on cannot be {state}"
    return None if ok else f"is not clearly {state}"


def control_state_speed(control: PumpControl, max_speed: float, state: str) -> float | None:
    """The speed a limit state runs at (proposal §4.7): s_max at max_speed, no_flow and off,
    s_min at min_speed; None for active (solved)."""
    if state == "min_speed":
        return control.min_speed
    return None if state == "active" else max_speed


QTOL = 1.0e-8
"""m³/s; the status-logic flow tolerance of design §5."""
HTOL = 1.0e-4
"""m; the status-logic head tolerance of design §5."""
STATE_MARGIN = 0.05
"""m; derivations keep every status inequality of design §5 this far from its threshold, far
above htol, so the expected pump status or valve state is unambiguous."""


def port_elevation(valve: IsolationValve | CheckValve | ControlValve, port_id: str) -> float:
    port = next(p for p in valve.ports if p.id == port_id)
    return valve.elevation if port.elevation is None else port.elevation


def valve_state_problem(
    valve: IsolationValve | CheckValve | ControlValve,
    state: str,
    q: float,
    h_in: float,
    h_out: float,
    rho: float,
    margin: float,
    d_in: float | None = None,
    d_out: float | None = None,
    q_rel_tol: float = 1.0e-12,
    q_offset: float = 0.0,
) -> str | None:
    """None when ``state`` is the state the status rules of design §5.2/§5.3 select for this
    valve at flow q and port EGLs h_in, h_out, with every inequality cleared by ``margin``
    (m; −HTOL reproduces the rules exactly); otherwise what is wrong. d_in, d_out: inner
    diameters of the pipes on the inlet and outlet ports (control valves only); q_rel_tol: how
    closely an active FCV's flow must equal its setpoint (plus q_offset, EPANET's leak).

    Check valve (status active): open needs Q > 0 and EGL_in − EGL_out ≥ h_c; closed needs
    Q = 0 and EGL_in − EGL_out < h_c (CLOSED → OPEN above h_c + htol). PRV / PSV / FCV (status
    active): EPANET 2.2 prvstatus / psvstatus / fcvstatus (hydstatus.c:242-398, research notes
    §C.4) in EGL form, with h_set from ``setpoint_head`` and hml = K_open Q²/(2gA_in²); our
    FCV closes on reverse head (design §12).
    """
    dh = h_in - h_out

    def expect(want: str) -> str | None:
        return None if state == want else f"should be {want}, not {state}"

    if isinstance(valve, IsolationValve):
        return expect("closed" if valve.status == "isolated" else "open")
    if isinstance(valve, CheckValve):
        if valve.status != "active":
            return expect("closed" if valve.status == "locked_closed" else "open")
        h_c = valve.cracking_pressure / (rho * G)
        if state == "open":
            return None if q > QTOL and dh - h_c >= margin else "is not clearly open"
        if state == "closed":
            return None if q == 0.0 and h_c - dh >= margin else "is not clearly closed"
        return f"a check valve cannot be {state}"
    if valve.status != "active":
        return expect("closed" if valve.status == "failed_closed" else "open")
    if d_in is None or d_out is None:
        raise ValueError("control valves need the inlet and outlet pipe diameters")
    hml = valve_loss(valve_k(valve.valve_type, valve.resistance, d_in), q, d_in)
    if valve.valve_type == "fcv":
        if state == "active":
            ok = (
                abs(q - valve.setpoint - q_offset) <= q_rel_tol * valve.setpoint
                and dh - hml >= margin
            )
        elif state == "open":
            ok = QTOL < q <= valve.setpoint * (1.0 - 1.0e-3) and dh >= 0.0
        else:
            ok = q == 0.0 and dh <= -margin
        return None if ok else f"is not clearly {state}"
    if valve.valve_type == "prv":
        h_set = setpoint_head(port_elevation(valve, "outlet"), valve.setpoint, rho, q, d_out)
        if state == "active":
            ok = q > QTOL and h_in - hml - h_set >= margin
        elif state == "open":
            ok = q > QTOL and h_set - h_out >= margin
        else:
            to_active = h_in > h_set - margin and h_out < h_set + margin
            to_open = h_in < h_set + margin and h_in > h_out - margin
            ok = q == 0.0 and not to_active and not to_open
        return None if ok else f"is not clearly {state} (h_set {h_set})"
    h_set = setpoint_head(port_elevation(valve, "inlet"), valve.setpoint, rho, q, d_in)
    if state == "active":
        ok = q > QTOL and h_set - (h_out + hml) >= margin
    elif state == "open":
        ok = q > QTOL and h_in - h_set >= margin
    else:
        to_open = h_out > h_set - margin and h_in > h_out - margin
        to_active = h_in > h_set - margin and h_in > h_out - margin
        ok = q == 0.0 and not to_open and not to_active
    return None if ok else f"is not clearly {state} (h_set {h_set})"


# --- Status transitions (a held pump's closed state, CLAUDE.md D9) ----------------------------
# The state tests above ask whether a status is clearly the one the rules select, so they fail
# wherever two statuses both hold: a check valve, PRV or PSV open (or active) at zero flow is
# "not clearly" so. EPANET 2.2's rules (src/hydstatus.c, tag v2.2) instead move an element from
# its current status, and a held pump's closed state holds unless some element's rule moves it
# there (CLAUDE.md D9). These are those transitions in EGL form (design §5): each returns the
# status the rule moves the element to, or None where it keeps its status. Every head inequality
# that moves an element must hold by ``tol`` (m; tol = HTOL is the rule exactly, a larger tol
# counts only a clear move, in the closed state's favour); flows are compared with Qtol (or a
# setpoint) as the rules compare them. A NaN head moves nothing.


def one_way_move(state: str, q: float, excess: float, tol: float) -> str | None:
    """EPANET 2.2's cvstatus (hydstatus.c:177-202) for a check valve or a relief valve in
    ``state`` at flow q, excess = EGL_in − EGL_out − h_c (h_c a check valve's cracking head,
    design §5.2, or a relief valve's h_set, decision 10). Open: closed on a reverse head,
    excess < −tol (line 193), or a reverse flow, q < −Qtol (lines 194, 199); otherwise it stays
    open, at zero flow with |excess| ≤ tol too (line 200). Closed: open once excess > tol with
    q ≥ −Qtol (line 195); within tol it stays closed (line 200)."""
    if state == "open":
        return "closed" if excess < -tol or q < -QTOL else None
    if state == "closed":
        return "open" if excess > tol and q >= -QTOL else None
    raise ValueError(f"a one-way valve has no state {state!r}")


def relief_move(
    valve: ReliefValve, state: str, q: float, h_in: float, h_out: float, rho: float, tol: float
) -> str | None:
    """A relief valve's transition: cvstatus with the cracking head h_set (decision 10,
    ``one_way_move``); a locked-closed valve never moves."""
    if valve.status == "locked_closed":
        return None
    return one_way_move(state, q, h_in - h_out - relief_law(valve, rho).h_set(), tol)


def valve_move(
    valve: IsolationValve | CheckValve | ControlValve,
    state: str,
    q: float,
    h_in: float,
    h_out: float,
    rho: float,
    tol: float,
    d_in: float | None = None,
    d_out: float | None = None,
) -> str | None:
    """A valve's transition at flow q and port EGLs h_in, h_out (d_in, d_out: the inlet and
    outlet pipes' inner diameters, control valves only). A valve whose status the user fixed
    never moves. A check valve: ``one_way_move`` with its cracking head (design §5.2). A PRV:
    prvstatus (hydstatus.c:242-299), a PSV: psvstatus (302-359), in EGL form with h_set from
    ``setpoint_head`` and hml = K_open Q|Q|/(2gA_in²), as ``valve_state_problem``; a reverse flow
    q < −Qtol closes either from active or open (lines 274, 280, 334, 340). An FCV: fcvstatus
    (362-398) with design §5.3's departures as TSD §5.4 states them (``free_levels`` writes the
    same rule): a reverse flow q < −Qtol closes it (EPANET's XFCV passes it); active opens once
    H_in − H_out < hml − tol, hml its fully open loss at Q_set (EPANET: −Htol, lines 385-388);
    open turns active once Q ≥ Q_set (lines 393-396); closed opens on a forward head
    H_in − H_out > tol."""
    if isinstance(valve, IsolationValve) or valve.status != "active":
        return None
    if isinstance(valve, CheckValve):
        return one_way_move(state, q, h_in - h_out - valve.cracking_pressure / (rho * G), tol)
    if state not in ("active", "open", "closed"):
        raise ValueError(f"a control valve has no state {state!r}")
    if d_in is None or d_out is None:
        raise ValueError("control valves need the inlet and outlet pipe diameters")
    if state != "closed" and q < -QTOL:
        return "closed"
    k_open = valve_k(valve.valve_type, valve.resistance, d_in)
    if valve.valve_type == "fcv":
        if state == "active":
            hml = valve_loss(k_open, valve.setpoint, d_in)
            return "open" if h_in - h_out < hml - tol else None
        if state == "open":
            return "active" if q >= valve.setpoint else None
        return "open" if h_in - h_out > tol else None
    hml = valve_loss(k_open, q, d_in)
    if valve.valve_type == "prv":
        h_set = setpoint_head(port_elevation(valve, "outlet"), valve.setpoint, rho, q, d_out)
        if state == "active":
            return "open" if h_in - hml < h_set - tol else None  # line 275
        if state == "open":
            return "active" if h_out >= h_set + tol else None  # line 281
        if h_in >= h_set + tol and h_out < h_set - tol:  # line 286
            return "active"
        return "open" if h_in < h_set - tol and h_in > h_out + tol else None  # line 287
    h_set = setpoint_head(port_elevation(valve, "inlet"), valve.setpoint, rho, q, d_in)
    if state == "active":
        return "open" if h_out + hml > h_set + tol else None  # line 335
    if state == "open":
        return "active" if h_in < h_set - tol else None  # line 341
    if h_out > h_set + tol and h_in > h_out + tol:  # line 346
        return "open"
    return "active" if h_in >= h_set + tol and h_in > h_out + tol else None  # line 347


def pump_move(
    status: Literal["on", "off"],
    curve: PumpCurve,
    speed: float,
    state: str,
    q: float,
    lift: float,
    tol: float,
) -> str | None:
    """A fixed-speed pump's transition (design §5.1) at flow q and lift EGL_d − EGL_s, S =
    s²H₀(0): running closes once lift > S + tol (EPANET 2.2 pumpstatus, hydstatus.c:234-235)
    or on a reverse flow q < −Qtol (its integral check, design §5.1); no_flow re-opens once
    S − lift > tol (linkstatus re-opens an XHEAD pump, lines 131-136, and design §5.1 keeps it
    open at a lift at or below S; the tolerance in the closed state's favour, as
    ``closed_state_changes``); a pump that is off never moves."""
    if status == "off":
        return None
    shutoff = shutoff_head(curve, speed)
    if state == "running":
        return "no_flow" if lift > shutoff + tol or q < -QTOL else None
    if state == "no_flow":
        return "running" if shutoff - lift > tol else None
    raise ValueError(f"a pump that is on cannot be {state}")


def controlled_pump_move(
    status: Literal["on", "off"],
    curve: PumpCurve,
    control: PumpControl,
    max_speed: float,
    state: str,
    q: float,
    lift: float,
    tol: float,
) -> str | None:
    """A flow-controlled pump's transition (CLAUDE.md D11, the rules of TSD §5.4) at flow q and
    lift, with F, s_lo and S as in ``controlled_pump_state_problem``. Active: max_speed once
    lift > F(s_max, Q_set) + tol (A1), min_speed once lift < F(s_lo, Q_set) − tol (A2).
    max_speed: active once Q ≥ Q_set (X1, EPANET 2.2 fcvstatus), no_flow once lift > S_max +
    tol or on a reverse flow q < −Qtol (X2, pumpstatus at s_max). min_speed: active once
    Q ≤ Q_set (N1), no_flow once lift > S_min + tol (N2). no_flow: max_speed once S_max − lift
    > tol (C1, which re-opens it at a lift at or below S_max; the tolerance in the closed
    state's favour). A pump that is off never moves; A0 (a starved pump) needs a side without a
    head, which this is not asked about."""
    if status == "off":
        return None
    q_set = control.setpoint
    if state == "active":
        if lift > pump_head(curve, max_speed, q_set) + tol:
            return "max_speed"
        s_lo = stable_min_speed(curve, control, max_speed)
        return "min_speed" if lift < pump_head(curve, s_lo, q_set) - tol else None
    if state == "max_speed":
        if q >= q_set:
            return "active"
        stops = lift > shutoff_head(curve, max_speed) + tol or q < -QTOL
        return "no_flow" if stops else None
    if state == "min_speed":
        if q <= q_set:
            return "active"
        return "no_flow" if lift > shutoff_head(curve, control.min_speed) + tol else None
    if state == "no_flow":
        return "max_speed" if shutoff_head(curve, max_speed) - lift > tol else None
    raise ValueError(f"a pump that is on cannot be {state}")


# --- Branch components (tee, wye) -------------------------------------------------------------

TEE_FALLBACK_DARBY_NAME = "Tee, Through-branch, (as elbow), flanged, (r/D = 1)"
"""Darby 3-K entry design §5.4 names for a tee whose branch carries the combined flow."""
DARBY_TABLE_DIAMETERS = (fluids.piping.S40i[0] / 1000.0, fluids.piping.S40i[-1] / 1000.0)
"""m. Darby3K(Di=...) maps Di to a nominal size through the schedule-40 table fluids.piping.S40i
(mm) / NPS40, extrapolating outside it (research notes fluids_reference.md §1.9); a diameter
outside the table is evaluated at its nearest end (and flagged by the solver)."""


def darby_table_diameter(d: float) -> float:
    """d held inside the schedule-40 table Darby3K interpolates on."""
    low, high = DARBY_TABLE_DIAMETERS
    return min(max(d, low), high)


BranchKind = Literal["tee", "wye"]
RUN_PORTS: dict[BranchKind, tuple[str, str]] = {
    "tee": ("run_inlet", "run_outlet"),
    "wye": ("inlet", "outlet_1"),
}
BRANCH_PORT: dict[BranchKind, str] = {"tee": "branch", "wye": "outlet_2"}


@dataclass(frozen=True)
class BranchLosses:
    """Solved branch pattern. offsets[p] = EGL(p) − EGL(combined port), m; the combined
    port's offset is 0 (design §5.4: the path loss sits on the non-combined leg)."""

    pattern: str
    combined_port: str | None
    offsets: dict[str, float]
    k_factors: dict[str, float]
    fallback: bool


CRANE_STEPS = (0.4, 0.5, 0.6)
"""Flow ratios at which the Crane tee functions switch formula (fluids 1.3.1 source: G at 0.4
or 0.6, M at 0.5, C at 0.4; research notes fluids_reference.md §1.8.5). fluids applies the
lower formula at the step itself (``Q_ratio <= 0.4`` etc.)."""
TANGENT_HALF_WIDTH = 1.0e-6
"""Half-width of the central difference that gives the slope of a Crane K in the split. On
each side of a step the Crane K is a polynomial of degree at most 3 in the split (G, C, M
linear or constant times a quadratic, fluids source), so the difference is exact to
h² K'''/6 ≈ 1e-10 and rounding (≈ 1e-16 K/h): far below anything a case resolves."""


@dataclass(frozen=True)
class CraneGeometry:
    """One Crane-covered pattern of a branch: angle (°), D_run (the combined port's pipe),
    D_branch, and whether the flow diverges from the combined port."""

    angle: float
    d_run: float
    d_branch: float
    diverging: bool

    def k(self, q: float) -> tuple[float, float]:
        """(K_run, K_branch) from the fluids Crane functions at split q = Q_branch/Q_comb,
        called with Q_comb = 1 (the functions depend on the flows through q only)."""
        ff = fluids.fittings
        args = (self.d_run, self.d_branch, 1.0 - q, q, self.angle)
        if self.diverging:
            return float(ff.K_run_diverging_Crane(*args)), float(ff.K_branch_diverging_Crane(*args))
        return float(ff.K_run_converging_Crane(*args)), float(ff.K_branch_converging_Crane(*args))


SplitK = Callable[[CraneGeometry, float], tuple[float, float]]
"""A rule giving (K_run, K_branch) of a Crane pattern at split q, in place of the fluids
values at the solved split: the outer loop's tangent or a K held across a step (design
§5.4)."""


def held_k(splits: Sequence[float]) -> SplitK:
    """K held at the mean of the fluids values at ``splits`` (one split: K frozen there),
    whatever the split: design §5.4's hold across a correlation step."""

    def rule(geometry: CraneGeometry, q: float) -> tuple[float, float]:
        values = [geometry.k(s) for s in splits]
        return (
            sum(v[0] for v in values) / len(values),
            sum(v[1] for v in values) / len(values),
        )

    return rule


def tangent_k(q0: float, half_width: float = TANGENT_HALF_WIDTH) -> SplitK:
    """The outer loop's K update (design §5.4): the Crane K linearized in the split about the
    last split q0, K(q0) + K'(q0)(q − q0), the value and the central-difference slope taken
    from fluids on q0's side of every step."""
    if crane_step_distance(q0) <= half_width:
        raise ValueError(f"split {q0} is within the difference stencil of a Crane step")

    def rule(geometry: CraneGeometry, q: float) -> tuple[float, float]:
        k0 = geometry.k(q0)
        up, down = geometry.k(q0 + half_width), geometry.k(q0 - half_width)
        slope = [(u - d) / (2.0 * half_width) for u, d in zip(up, down, strict=True)]
        return k0[0] + slope[0] * (q - q0), k0[1] + slope[1] * (q - q0)

    return rule


@dataclass(frozen=True)
class StepHold:
    """A Crane K held across a correlation step (design §5.4): the outer loop's split
    alternates between split_a ≤ step < split_b, and K is held at the mean of the fluids values
    at the two (``held_k``) while the solved split stays between them."""

    step: float
    split_a: float
    split_b: float

    def to_json(self) -> dict[str, float]:
        return {"step": self.step, "splitA": self.split_a, "splitB": self.split_b}

    @classmethod
    def from_json(cls, data: Mapping[str, float]) -> "StepHold":
        return cls(data["step"], data["splitA"], data["splitB"])

    def rule(self) -> SplitK:
        return held_k((self.split_a, self.split_b))


def _combined_port(kind: BranchKind, flows: Mapping[str, float]) -> str:
    """The port that carries the combined flow: the one with the largest |q|. A tie (one leg
    carries no flow) goes to a run port, preferring one with inflow, so a dead branch or a
    dead run leg is the Crane pattern with q = 0 or q = 1 (design §5.4)."""
    runs = RUN_PORTS[kind]
    order = [*runs, BRANCH_PORT[kind]]
    biggest = max(abs(flows[p]) for p in order)
    ties = [p for p in order if abs(flows[p]) == biggest]
    for p in ties:
        if p in runs and flows[p] > 0.0:
            return p
    return ties[0]


def branch_losses(
    kind: BranchKind,
    angle: float,
    flows: Mapping[str, float],
    diameters: Mapping[str, float],
    nu: float,
    g: float = G,
    split_k: SplitK | None = None,
) -> BranchLosses:
    """Crane path losses for one branch component (design §5.4).

    flows: flow into the component at each port, m³/s; diameters: inner diameter of the pipe
    connected at each port, m. With combined port c (diameter D_c = D_run, area A_c,
    v_c = Q_comb/A_c) and branch diameter D_b:

    - diverging (inflow at c, a run port): EGL(p) = EGL(c) − K_p v_c²/(2g), with
      K_branch_diverging_Crane / K_run_diverging_Crane(D_c, D_b, Q_run_out, Q_branch_out, θ);
    - converging (outflow at c, a run port): EGL(p) = EGL(c) + K_p v_c²/(2g), with
      K_branch_converging_Crane / K_run_converging_Crane(D_c, D_b, Q_run_in, Q_branch_in, θ);
    - tee with the combined flow in the branch: each run leg x uses
      Darby3K(Di = D_x, Re = Re_x, name = TEE_FALLBACK_DARBY_NAME) on its own velocity v_x,
      EGL(x) = EGL(branch) ∓ K_x v_x²/(2g) (− when the branch is the inlet), with D_x held
      inside the schedule-40 table (``darby_table_diameter``).

    ``split_k`` replaces the two Crane calls by a rule in the split q = Q_branch/Q_comb (a
    tangent or a held K, design §5.4); it does not apply to the Darby fallback.
    """
    ff = fluids.fittings
    runs = RUN_PORTS[kind]
    branch = BRANCH_PORT[kind]
    if all(flows[p] == 0.0 for p in (*runs, branch)):
        zero = dict.fromkeys((*runs, branch), 0.0)
        return BranchLosses("no flow", None, zero, dict(zero), False)

    c = _combined_port(kind, flows)
    if c in runs:
        r = runs[1] if c == runs[0] else runs[0]
        d_run, d_branch = diameters[c], diameters[branch]
        v_c = flows[c] / area(d_run)
        head = v_c * v_c / (2.0 * g)
        diverging = flows[c] > 0.0
        sign = -1.0 if diverging else 1.0
        q_run, q_branch = sign * flows[r], sign * flows[branch]
        if split_k is not None:
            geometry = CraneGeometry(angle, d_run, d_branch, diverging)
            k_r, k_b = split_k(geometry, q_branch / (q_run + q_branch))
        elif diverging:
            k_r = float(ff.K_run_diverging_Crane(d_run, d_branch, q_run, q_branch, angle))
            k_b = float(ff.K_branch_diverging_Crane(d_run, d_branch, q_run, q_branch, angle))
        else:
            k_r = float(ff.K_run_converging_Crane(d_run, d_branch, q_run, q_branch, angle))
            k_b = float(ff.K_branch_converging_Crane(d_run, d_branch, q_run, q_branch, angle))
        offsets = {c: 0.0, r: sign * k_r * head, branch: sign * k_b * head}
        pattern = f"diverging from {c}" if diverging else f"converging to {c}"
        return BranchLosses(pattern, c, offsets, {r: k_r, branch: k_b}, False)

    if kind == "wye":
        raise ValueError("no cited correlation for a wye whose outlet_2 carries the combined flow")
    if split_k is not None:
        raise ValueError("a split rule applies to the Crane patterns only")
    sign = -1.0 if flows[branch] > 0.0 else 1.0
    offsets = {branch: 0.0}
    k_factors = {}
    for x in runs:
        d = diameters[x]
        v = flows[x] / area(d)
        k = float(
            ff.Darby3K(Di=darby_table_diameter(d), Re=abs(v) * d / nu, name=TEE_FALLBACK_DARBY_NAME)
        )
        k_factors[x] = k
        offsets[x] = sign * k * v * v / (2.0 * g)
    pattern = "diverging from branch" if sign < 0.0 else "converging to branch"
    return BranchLosses(pattern, branch, offsets, k_factors, True)


ZERO_FLOW_PROBE = 1.0e-9
"""Flow just leaving or entering a dead leg, as a fraction of the through flow, at which
``zero_flow_limits`` reads the two Crane patterns (their q -> 0 limits)."""


def zero_flow_limits(
    kind: BranchKind,
    angle: float,
    flows: Mapping[str, float],
    diameters: Mapping[str, float],
    nu: float,
    dead: str,
) -> tuple[tuple[str, float], tuple[str, float]]:
    """The two zero-flow readings of a dead leg's port head (design §5.4). With no flow in
    ``dead`` and the through flow in the other two legs, a pattern with flow just leaving
    through ``dead`` (diverging from the inflow port) and one with flow just entering it
    (converging to the outflow port) give different port heads at q -> 0, e.g. K = 1.0 and
    −0.9 on the combined velocity for an equal tee's branch (fluids): any port head between
    them is consistent with zero flow. Each reading is ``branch_losses`` at a probe flow of
    ZERO_FLOW_PROBE × the through flow; returns ((combined port, offset) leaving, (combined
    port, offset) entering), the limit being EGL(combined port) + offset."""
    others = [p for p in flows if p != dead]
    q_in = next(p for p in others if flows[p] > 0.0)
    q_out = next(p for p in others if flows[p] < 0.0)
    through = flows[q_in]
    delta = ZERO_FLOW_PROBE * through
    readings: list[tuple[str, float]] = []
    for into_dead, supply in ((-delta, q_in), (delta, q_out)):
        probe = dict(flows)
        probe[dead] = into_dead
        probe[supply] -= into_dead
        losses = branch_losses(kind, angle, probe, diameters, nu)
        if losses.fallback or losses.combined_port is None:
            raise ValueError("zero-flow limits need a Crane pattern on both sides")
        readings.append((losses.combined_port, losses.offsets[dead]))
    return readings[0], readings[1]


def crane_step_distance(q_ratio: float) -> float:
    """Distance of a flow ratio q from the steps of the Crane tee correlations (q = 0.4, 0.5,
    0.6; research notes fluids_reference.md §1.8.5): derivations keep it clear of them."""
    return min(abs(q_ratio - step) for step in CRANE_STEPS)


def q_ratio(losses: BranchLosses, flows: Mapping[str, float], kind: BranchKind) -> float:
    """Branch flow over combined flow, |Q_branch / Q_comb|, of a Crane-covered pattern."""
    assert losses.combined_port is not None
    return abs(flows[BRANCH_PORT[kind]] / flows[losses.combined_port])
