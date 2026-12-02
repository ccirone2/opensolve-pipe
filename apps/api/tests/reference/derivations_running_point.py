"""Closed forms for a fixed-speed pump whose EPANET 2.2 rule has no consistent state (loose ends
C, item II; CLAUDE.md D9, the deliberate departure decided for METHOD_VERSION 1.6.5; TSD §5.4
*Pumps*; docs/proposals/loose-ends.md §3 CS-2 for the band that stays).

Written from the decisions, the models and the suite's own laws by a tester who did not read
``services/``; nothing here imports ``opensolve_pipe.services``. The laws: ``line.Line``
(Darcy–Weisbach, f from ``fluids.friction.Colebrook`` (Colebrook 1939)); ``element_laws.pump_head``
(SciPy's ``PchipInterpolator`` through the rated-speed points, straight end-slope extension, the
affinity laws, design §2.2); EPANET 2.2 pumpstatus on the EGL (TSD §5.4: a pump closes when the
head across it would exceed its shutoff head s²H₀(0), and a closed pump re-opens once the head
across it at zero flow is at or below it). Every level, length, bore, roughness (4.5·10⁻⁵ m, a
custom pipe) and curve point is a test input; the liquid is the suite's test liquid A (998 kg/m³,
1 mPa·s).

The physics
-----------

The line (``derivations_messages_a2.PumpLine``): R1 (z 0, level 2 m) → L1 (10 m of 0.1 m pipe) →
PU (curve, s = 1) → L2 (20 m) → R2 (level h2), all at elevation 0. With Q the pump's flow its
running points are the forward roots of

    g(Q) = H(Q) − H_sys(Q),   H(Q) = s²H₀(Q/s),   H_sys(Q) = (h2 − H_R1) + h_L1(Q) + h_L2(Q),

and a root is stable when the pump's slope lies below the system's, H'(Q) < H_sys'(Q) (g falls
through zero). On a curve whose head rises above its shutoff head (drooping, flat-topped,
rising), EPANET 2.2's rule can leave such a pump with no consistent state: open, the head across
it at its running point exceeds its shutoff head s²H₀(0), so the rule closes it; closed, the head
across it at zero flow (the static rise h2 − H_R1: no line loses anything at Q = 0) is at or
below s²H₀(0), so the rule opens it again. 1.6.4 reports such a line not converged ('statuses
oscillate between states already solved (components: PU)'). **From 1.6.5 the pump is reported
running at its running point** wherever (a) the static rise is at or below s²H₀(0), (b) the line
has exactly one stable forward root, (c) its head exceeds s²H₀(0), and (d) it stays within the
curve's highest point s² max(H₀ at the data points) (``rule_ii_point``). Everywhere else EPANET
2.2's rule holds as before:

- (i) a static rise above s²H₀(0) and within the curve's highest point (CS-2's band): the closed
  state is consistent (the head across it at zero flow exceeds the shutoff head), so the pump is
  held at no flow with today's words, "but not its curve's peak" (``band_problem``);
- (ii) a running point whose head lies above the curve's highest point, on the rising end
  tangent: not converged, as today (``above_top_point``);
- (iii) speed-controlled pumps (CLAUDE.md D11): unchanged (``test_messages_a2``'s cases).

**The highest point.** SciPy's PCHIP is monotone between consecutive data points (Fritsch and
Carlson 1980; its slope is 0 at an interior point where the secants change sign or one is zero),
so its largest value on the data's flow range is the largest data head (``highest_head``;
``highest_by_sampling`` checks it on the suite's own law).

**The roots.** ``forward_roots`` samples g on a grid of 6,000 flows over the curve's data
(spacing s·x_last/6000) and brackets every sign change for ``brentq``. Past the last point the
pump head is the straight end tangent and H_sys is convex in Q (its second differences are
checked to be non-negative on the grid), so g is concave there and has at most two roots; the
grid runs on (geometrically) until g and its slope are both negative, beyond which g stays
negative. Each root's stability is read from the PCHIP's slope (``CurveFit.slope``) and a central
difference of H_sys.

The cases (static rise h2 − 2 m; s²H₀(0) = 30 m on every shape below):

- the drooping curve 30/31/28/20 m at 0/0.01/0.02/0.03 m³/s (CS-2's): h2 31.5 m (rise 29.5 m),
  one stable root at 0.013879 m³/s, head 30.398 m; h2 31.0 m (29.0 m), 0.015011 m³/s, 30.042 m;
  h2 32.0 m (30.0 m, the shutoff head itself: closed, the head across is at the shutoff head, so
  the rule opens it), 0.012498 m³/s, 30.736 m;
- flat_top 30/31/31/20, rise_level 30/31/31/31, rising 30/31/32/33 (at 0/0.01/0.02/0.03) and
  two_maxima 30/31/29/31/20 (at 0/0.01/0.02/0.03/0.04), each at h2 31.5 m (shutoff − 0.5 m) and
  32.0 m (the shutoff head): one stable forward root within the highest point each (on flat_top
  and rise_level at the highest point itself, 31 m on the flat stretch of the PCHIP);
- **left out:** droop_then_rise 30/31/28/33 at 31.5 and 32.0 m has two stable forward roots, one
  on the falling stretch (0.013118 and 0.012016 m³/s, heads 30.31 and 30.68 m) and one far out
  on the rising end tangent (about 0.189 m³/s, about 176 m, above the 33 m highest point), with an
  unstable root between: which one a solve reaches depends on its path, so these points have no
  single expected answer (``test_droop_then_rise_has_two_stable_forward_roots``);
- negatives: every shape at h2 32.3 m (rise 30.3 m, in the band (30, top]): held at no flow
  (i); and the rising curve on a short line (5 m and 5 m) at h2 31.5 m: one root, 0.076393 m³/s at
  37.64 m, above the 33 m highest point (ii).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from tests.reference import derivations as dv
from tests.reference import derivations_messages_a2 as dm
from tests.reference import element_laws as el

Points = tuple[tuple[float, float], ...]

SHAPES: dict[str, Points] = {
    "drooping": dm.DROOPING,
    "flat_top": ((0.0, 30.0), (0.01, 31.0), (0.02, 31.0), (0.03, 20.0)),
    "rise_level": ((0.0, 30.0), (0.01, 31.0), (0.02, 31.0), (0.03, 31.0)),
    "rising": ((0.0, 30.0), (0.01, 31.0), (0.02, 32.0), (0.03, 33.0)),
    "droop_then_rise": ((0.0, 30.0), (0.01, 31.0), (0.02, 28.0), (0.03, 33.0)),
    "two_maxima": ((0.0, 30.0), (0.01, 31.0), (0.02, 29.0), (0.03, 31.0), (0.04, 20.0)),
}
"""(m³/s, m) at rated speed: the curve shapes of item II (test inputs), each 30 m at shutoff and
rising above it."""

SHUTOFF_LESS_HALF = 31.5
"""m: R2's level that puts the static rise 0.5 m below the 30 m shutoff head."""
AT_SHUTOFF = 32.0
"""m: R2's level that puts the static rise at the shutoff head."""
IN_BAND = 32.3
"""m: R2's level of CS-2's example, static rise 30.3 m, inside every shape's band (30, top]."""

GRID = 6000
"""Flows sampled over the curve's data (``forward_roots``)."""
SLOPE_STEP = 1.0e-9
"""m³/s: the central difference that gives H_sys'(Q) (H_sys is smooth in turbulent flow; the
difference is exact to about h² H_sys''' ≈ 10⁻¹⁴ against slopes of order 10² m/(m³/s))."""


@dataclass(frozen=True)
class RunningPoint:
    """A forward root of g(Q) = H(Q) − H_sys(Q)."""

    flow: float
    head: float
    """m: H(Q) = H_sys(Q), the head across the pump."""
    pump_slope: float
    system_slope: float

    @property
    def stable(self) -> bool:
        """The pump's slope below the system's: g falls through zero."""
        return self.pump_slope < self.system_slope


def line(shape: str, h2: float, l1: float = 10.0, l2: float = 20.0) -> dm.PumpLine:
    return dm.PumpLine(SHAPES[shape], h2, l1=l1, l2=l2)


def system_head(pl: dm.PumpLine, q: float) -> float:
    """H_sys(Q) = (h2 − H_R1) + h_L1(Q) + h_L2(Q)."""
    return dm.static_rise(pl.h2) + pl.suction.head_loss(q, dm.NU) + pl.discharge.head_loss(q, dm.NU)


def highest_head(points: Sequence[tuple[float, float]], speed: float) -> float:
    """s² × the largest data head: the PCHIP's largest value over its data (module docstring)."""
    return speed * speed * max(h for _, h in points)


def highest_by_sampling(
    points: Sequence[tuple[float, float]], speed: float, n: int = 30001
) -> float:
    """The suite's law s²H₀(Q/s) sampled at n flows over [0, s × the last point's flow]."""
    fit = el.head_fit(dm.curve(points))
    x_last = points[-1][0]
    return max(speed * speed * fit.value(float(x)) for x in np.linspace(0.0, x_last, n))


def forward_roots(pl: dm.PumpLine) -> list[RunningPoint]:
    """Every root of g on Q > 0 (module docstring, *The roots*), in flow order."""
    s = pl.speed
    fit = el.head_fit(dm.curve(pl.points))

    def pump(q: float) -> float:
        return s * s * fit.value(q / s)

    def g(q: float) -> float:
        return pump(q) - system_head(pl, q)

    x_last = s * pl.points[-1][0]
    flows = [float(q) for q in np.linspace(0.0, x_last, GRID + 1)[1:]]
    tail = x_last
    step = x_last / GRID
    while True:
        tail += step
        step *= 1.01
        flows.append(tail)
        slope = (g(tail + SLOPE_STEP) - g(tail - SLOPE_STEP)) / (2.0 * SLOPE_STEP)
        if g(tail) < 0.0 and slope < 0.0 and tail > 2.0 * x_last:
            break
        if tail > 100.0:
            raise ValueError("g does not turn negative on the end tangent")
    tangent = [q for q in flows if q >= x_last]
    sys_values = [system_head(pl, q) for q in tangent]
    for a, b, c, qa, qb, qc in zip(
        sys_values, sys_values[1:], sys_values[2:], tangent, tangent[1:], tangent[2:], strict=False
    ):
        # second divided difference of H_sys on the uneven tangent grid
        if (c - b) / (qc - qb) - (b - a) / (qb - qa) < -1.0e-9 * abs(b):
            raise ValueError("H_sys is not convex past the curve's last point")
    values = [g(q) for q in flows]
    if values[0] == 0.0:
        raise ValueError("a root at the first sample")
    roots: list[RunningPoint] = []
    for qa, qb, ga, gb in zip(flows, flows[1:], values, values[1:], strict=False):
        if gb == 0.0 or ga * gb < 0.0:
            q = float(brentq(g, qa, qb, xtol=1.0e-16, rtol=1.0e-15, maxiter=500))
            sys_slope = (system_head(pl, q + SLOPE_STEP) - system_head(pl, q - SLOPE_STEP)) / (
                2.0 * SLOPE_STEP
            )
            roots.append(RunningPoint(q, pump(q), s * fit.slope(q / s), sys_slope))
    return roots


def rule_ii_point(pl: dm.PumpLine) -> RunningPoint:
    """The running point item II reports: (a)–(d) of the module docstring hold, else raises."""
    shutoff = dm.shutoff(pl.points, pl.speed)
    top = highest_head(pl.points, pl.speed)
    rise = dm.static_rise(pl.h2)
    if rise > shutoff:
        raise ValueError(f"static rise {rise} above the shutoff head {shutoff}: closed holds")
    roots = forward_roots(pl)
    stable = [r for r in roots if r.stable]
    if len(stable) != 1:
        raise ValueError(f"{len(stable)} stable forward roots: {roots}")
    [point] = stable
    if point.head - shutoff <= el.HTOL:
        raise ValueError("the running point's head is not above the shutoff head")
    if point.head > top * (1.0 + 1.0e-12):
        raise ValueError("the running point lies above the curve's highest point")
    dv.require_regime(point.flow, dm.D, dm.NU, "turbulent")
    return point


def above_top_point(pl: dm.PumpLine) -> RunningPoint:
    """Item (ii): a closed state that the rule re-opens (static rise at or below the shutoff
    head) and one forward root, stable, whose head lies above the curve's highest point by more
    than STATE_MARGIN, on the rising end tangent."""
    shutoff = dm.shutoff(pl.points, pl.speed)
    top = highest_head(pl.points, pl.speed)
    if dm.static_rise(pl.h2) > shutoff:
        raise ValueError("closed holds")
    roots = forward_roots(pl)
    if len(roots) != 1 or not roots[0].stable:
        raise ValueError(f"not one stable root: {roots}")
    [point] = roots
    if point.head - top < el.STATE_MARGIN or point.flow <= pl.speed * pl.points[-1][0]:
        raise ValueError("the running point is not on the end tangent above the highest point")
    return point


def band_problem(pl: dm.PumpLine) -> str | None:
    """Item (i): None when the static rise lies in (s²H₀(0), top], each end cleared by
    STATE_MARGIN, so EPANET 2.2's rule holds the pump closed (pump_state_problem 'no_flow')."""
    rise = dm.static_rise(pl.h2)
    top = highest_head(pl.points, pl.speed)
    if top - rise < el.STATE_MARGIN:
        return "the static rise is not within the curve's highest point"
    curve = dm.curve(pl.points)
    return el.pump_state_problem("on", curve, pl.speed, "no_flow", 0.0, rise, el.STATE_MARGIN)


def port_heads(pl: dm.PumpLine, q: float) -> dict[str, float]:
    """EGL at each port with Q through the line: R1, PU:suction = H_R1 − h_L1(Q), PU:discharge
    = h2 + h_L2(Q), R2."""
    return {
        "R1:port_1": dm.H_R1,
        "PU:suction": dm.H_R1 - pl.suction.head_loss(q, dm.NU),
        "PU:discharge": pl.h2 + pl.discharge.head_loss(q, dm.NU),
        "R2:port_1": pl.h2,
    }
