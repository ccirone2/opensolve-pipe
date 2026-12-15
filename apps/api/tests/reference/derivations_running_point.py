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
- **not item II's:** droop_then_rise 30/31/28/33 at 31.5 and 32.0 m has two stable forward roots,
  one on the falling stretch (0.013118 and 0.012016 m³/s, heads 30.31 and 30.68 m) and one far
  out on the rising end tangent (about 0.189 m³/s, about 176 m, above the 33 m highest point),
  with an unstable root between (``test_droop_then_rise_has_two_stable_forward_roots``); its
  expected answer is the first of them (*The first stable root*, below);
- negatives: every shape at h2 32.3 m (rise 30.3 m, in the band (30, top]): held at no flow
  (i); and the rising curve on a short line (5 m and 5 m) at h2 31.5 m: one root, 0.076393 m³/s at
  37.64 m, above the 33 m highest point (ii).

The first stable root
---------------------

CLAUDE.md D9 (*Which root*): a pump started from rest reaches the lowest stable root, since its
head at zero flow is at or above the system's and the flow grows to the first crossing.
docs/proposals/solver-limits.md §4 (slice A, METHOD_VERSION 1.6.7) has the solve report it where
1.6.6 could reach a later root, zero flow or no answer, depending on the processor's math
kernels. On a line with several stable forward roots the expected answer is therefore

    Q₁ = the smallest Q > 0 at which g turns from + to −

(``first_stable_root``), derived without the 6,000-flow grid's sampling:

- **The bracket** (stated per case, ``FirstRootCase.bracket``): the curve's falling data piece
  (0.01, 0.02) m³/s at s = 1 on every case here. SciPy's PCHIP does not rise on a piece whose
  data fall (Fritsch–Carlson, above), and H_sys rises strictly with Q > 0 (Darcy–Weisbach losses
  grow with the flow in every regime of ``derivations.friction_factor``; the self-check samples
  it), so g falls strictly on the piece: with g(lo) > 0 > g(hi) it has exactly one root there,
  which ``brentq`` finds (xtol 10⁻¹⁶, rtol 10⁻¹⁵); the residual's sign is then evaluated at
  Q₁(1 ∓ 10⁻⁹), + below and − above.
- **Nothing earlier** (``positive_below``): g > 0 on all of (0, lo]. Near zero, below half the
  flow at Re = 2000 (``derivations.RE_LAMINAR``: 1.571·10⁻⁴ m³/s on 0.1 m of liquid A), each pipe
  is laminar and loses exactly 128 ν L Q/(g π D⁴) (``derivations.friction_head_loss``), so
  H_sys(Q) = rise + k_lam Q; the PCHIP's first piece is the cubic s² p(Q/s), p(x) = c₀x³ + c₁x² +
  c₂x + c₃ from ``PchipInterpolator.c`` (SciPy's power basis in x − x₀, x₀ = 0), so for 0 < Q ≤
  ε, H(Q) − H(0) ≥ s Q (c₂ − |c₁| ε/s − |c₀| (ε/s)²), and g(Q) ≥ g(0) + Q (that slope − k_lam) > 0
  where g(0) = s²H₀(0) − rise ≥ 0 (zero at a tie) and the slope bound exceeds k_lam (here 149
  to 448 m/(m³/s), c₂ being the PCHIP's slope at zero flow, against k_lam 0.17 m/(m³/s) on 2 m +
  2 m and 1.25 on 10 m + 20 m). From ε to lo the interval is cut at the data flows and halved
  until on every cell [u, w] min(H(u), H(w)) − H_sys(w) > 0: H is monotone on the cell (one data
  piece), so its least value is at an end, and H_sys's largest is at w.

So Q₁ is the first crossing at every flow, not only at sampled ones: the scan-grid limit of the
solver's search (proposal §4, *Words, and their limit*) does not apply to these values. The
cases (liquid A, 0.1 m pipes of roughness 4.5·10⁻⁵ m, R1 at 2 m, s = 1; ``FIRST_ROOT_CASES``):

- two_maxima 30/31/29/31/20 m at 0/0.01/0.02/0.03/0.04 m³/s, 2 m + 2 m, R2 32 m (the tie):
  stable 0.01456179, unstable 0.02640236, stable 0.03168217 m³/s;
- hump 30/32/29/32/20 m at the same flows, 2 m + 2 m, R2 31.95 m (D9's own example, static rise
  0.05 m below the shutoff head): stable 0.015888, unstable 0.024569, stable 0.033061 m³/s;
- high_second_peak 30/31/29/36/20 m at the same flows, 10 m + 20 m, R2 32 m (the tie): stable
  0.01235223, unstable 0.02531849, stable 0.03265823 m³/s;
- late_peak_end 30/30.5/29/29.5/34 m at the same flows, 10 m + 20 m, R2 32 m (the tie): stable
  0.01016493, unstable 0.05055, stable 0.1074 m³/s on the rising end tangent;
- droop_then_rise 30/31/28/33 m at 0/0.01/0.02/0.03 m³/s, 10 m + 20 m, R2 31.5 m and 32 m: stable
  0.013118 and 0.012016 m³/s, then an unstable root near the last point (0.03067 and 0.03146
  m³/s) and a stable one on the rising end tangent (about 0.189 and 0.188 m³/s).

Each case's roots are also compared with the figures the proposal and D9 quote (the designer's
own brentq on these laws, docs/proposals/solver-limits.md §4 and CLAUDE.md D9), to their digits.

The closed tie
--------------

docs/proposals/solver-limits.md §4, trigger T3: a fixed-speed pump on a curve rising at zero
flow (the PCHIP's slope at Q = 0 is positive), on a line whose static rise equals its shutoff
head to the bit, h2 − H_R1 = s²H₀(0) in double precision (asserted on the suite's laws). By
EPANET 2.2's rule (CLAUDE.md D9, *A fixed-speed pump held running above its shutoff head*)
neither state holds there: closed, the head across it at zero flow is the static rise, at most
s²H₀(0), so the rule re-opens it; open, the head at its first running point lies above s²H₀(0)
+ Htol (by more than STATE_MARGIN, asserted), so the rule closes it. D9's hold applies, and by
*The first stable root* the pump runs at Q₁. In the solve's arithmetic the closed pump's head
across can come out a few units in the last place above s²H₀(0) (proposal §4: T3 fires on a
gain "within a round-off band of its shutoff head"), where the closed state seems to hold:
1.6.6 left each line below at no flow on one kernel set or both (the test module records it).

Q₁ is ``first_stable_root`` on each line at its speed (``TieCase`` adds s to a
``FirstRootCase``; its bracket is the falling data piece (s·0.01, s·0.02) m³/s): brentq there,
the residual's sign on both sides, and g > 0 at every flow below the piece. At the tie g(0) = 0
exactly, and ``positive_below``'s laminar slope bound (387 to 616 m/(m³/s) against k_lam 0.167
to 1.25) gives g > 0 on (0, ε]. Here the first crossing at every flow is also the first + to −
crossing at the scanned flows (proposal §4, *The search*: the curve's points and four equal parts
of each rising piece): g is positive at every flow of (0, s·0.01] and falls through Q₁ alone on
(s·0.01, s·0.02).

The lines (liquid A, 0.1 m pipes of roughness 4.5·10⁻⁵ m, R1 at 2 m, R2 at the families' level
H_R1 + s·s·30 m, rounded as double precision rounds it: 32 m at s = 1, 21.200000000000003 m at
s = 0.8, 26.3 m at s = 0.9; heads at 0/0.01/0.02/0.03/0.04 m³/s at rated speed; ``TIE_CASES``):
six of the slice-A review's random lines (``random.Random(166)``'s draws; each was at no flow on
1.6.6 with one kernel set or both), and one built here:

- rl_48: 30/31.87/24.78/33.83/11.36 m, s = 0.8, 10 m + 20 m: one forward root, 0.01000562 m³/s;
- rl_49: 30/32.91/29.27/30.09/18.46 m, s = 1, 10 m + 20 m: one, 0.01507311 m³/s;
- rl_298: 30/31.76/25.54/33.97/22.5 m, s = 1, 2 m + 2 m: stable 0.01337634, unstable
  0.02549833, stable 0.03516543 m³/s;
- rl_110: 30/32.43/29.99/30.71/13.88 m, s = 0.8, 2 m + 2 m: stable 0.01453945, unstable
  0.02025631, stable 0.02462950 m³/s;
- rl_256: 30/31.76/26.18/28.11/24.34 m, s = 0.8, 2 m + 2 m: one, 0.01087298 m³/s;
- rl_415: 30/32.47/29.63/32.62/17.4 m, s = 0.8, 2 m + 2 m: stable 0.01373647, unstable
  0.01849953, stable 0.02655219 m³/s;
- dip_higher_peak (built here): 30/33.2/29.4/34.1/18 m, s = 0.9, 2 m + 2 m: stable 0.01537817,
  unstable 0.02054049, stable 0.03077794 m³/s. s = 0.9 is a speed the family does not draw, and
  2 + 0.9·0.9·30 − 2 is 0.9·0.9·30 to the bit (at s = 0.7 the static rise would come out
  1.8·10⁻¹⁵ m below the shutoff head, not a tie).

The flows are this derivation's brentq values, written when the cases were added and compared
to their digits.

**Above the tie** (``TieCase.above``; the families' offset +10⁻⁶ m, R2 at (H_R1 + s·s·30) +
10⁻⁶): the static rise exceeds s²H₀(0) by 10⁻⁶ m (to 10⁻¹² m), so EPANET 2.2's rule keeps the
closed state (the head across at zero flow is not at or below s²H₀(0)), and every forward root
the scan finds has a head above s²H₀(0) + STATE_MARGIN, where the rule closes an open pump. D9
keeps that state: "a pump whose head across it at zero flow is above its shutoff head is still
held at no flow (``PUMP_FLOW_REVERSAL`` with CS-2's words and ``peakHead``, ``peakFlow``)"
(docs/proposals/loose-ends.md §3 CS-2), the static rise lying within the curve's highest point.
Near zero flow g climbs from −10⁻⁶ m and is positive beyond 10⁻⁶/(slope bound − k_lam), 1.6 to
2.6·10⁻⁹ m³/s (``positive_below``'s bound shifted by 10⁻⁶ m), so any balance there lies inside
Qtol (10⁻⁸ m³/s) of zero flow, with g rising through it.

Slice A's T2 and the typed tie
------------------------------

docs/proposals/solver-limits.md §4 *Left* (the slice-A review's TRACEABILITY-4) names two
outcomes of slice A that change a solved value and had no independent reference case;
``SLICE_A_CASES`` pins them. Here R1 may lie at a level h1 of its own (``LevelLine``;
``r1_head``), and the static rise is h2 − h1 as double precision subtracts it. On every other
line ``r1_head`` is H_R1 = 2 m, and h2 − 2.0 is the expression ``dm.static_rise`` evaluates, so
every earlier value is unchanged to the bit. As on every ``dm.PumpLine`` the pipes carry no
fittings, so neither reservoir adds an entrance or exit loss: each reservoir's port EGL is its
head (``derivations_messages_a2``, *Zero flow*), and H_sys is the static rise plus the two pipes'
Darcy–Weisbach losses, f by Colebrook.

- **T2, a pump converged open at zero flow** (proposal §4 *Where it runs*: "a tie line inside a
  2-tee Crane ladder converges straight to 0.0 on one kernel"; §10 *Cost*: the two_maxima tie
  line beside a 40-rung Crane ladder, 0.0 and −4.0·10⁻¹² m³/s on 1.6.6 by kernel set). The
  two_maxima curve on R1 (2 m) → 2 m → PU (s = 1) → 2 m → R2 at R1 + 30 m = 32 m, the static
  rise s²H₀(0) to the bit, and in the same project the review's ladder of 40 Crane-tee rungs
  between four reservoirs of its own (``ladder``). No connection joins the ladder to the line
  (``sections``: two connected parts, each with its own reservoirs), and a part exchanges no flow
  with another, so the line's steady state is the line's alone: Q₁ is the line's own, the law and
  bracket of ``FIRST_ROOT_CASES``' two_maxima (equal to the bit), and only the line's pump, pipes
  and ports are claimed, nothing of the ladder. The line alone (no rungs: its project is that
  case's) is pinned beside it.
- **The held closed tie of typed levels** (proposal §10, *The closed tie's decision holds for
  the rest of the run*; CLAUDE.md D9's band): t_7_1, R1 5.711 m → 2 m → PU (s = 1) → 100 m → R2
  25.411 m, the curve 19.7/21.01/15.14/19.86/0.59 m at 0/0.01/0.02/0.03/0.04 m³/s. The doubles
  nearest 25.411 and 5.711 differ by exactly 19.7_d + 2⁻⁴⁹, 19.7_d being the double nearest 19.7
  (0x1.3b33333333333p+4, its last mantissa bit 1): halfway between 19.7_d and the next double,
  so IEEE 754's round to nearest, ties to even, gives 19.7_d + 2⁻⁴⁸ = 19.700000000000003, one ulp
  (2⁻⁴⁸ m, 3.55·10⁻¹⁵ m) above the shutoff head s²H₀(0) = 19.7_d. That lies inside D9's closed
  tie band, max(8 ulp of s²H₀(0), 10⁻⁹ m) = 10⁻⁹ m (``closed_tie_band``), so T3 re-opens the
  pump and, for the rest of the solve, its rule re-opens it within the band (D9). Open at Q₁ its
  head lies above s²H₀(0) + STATE_MARGIN, where EPANET 2.2's rule closes it, and within the
  curve's highest point (21.01 m), so D9's hold keeps it running at its first stable root. Its
  companion with R2 10⁻⁶ m higher (``T_7_1_ABOVE``) lies 1.000000001·10⁻⁶ m above the shutoff
  head, outside the band: CS-2's no flow, as at *Above the tie*.

**The first turn** (``first_turn``). As *The first stable root*, except that the bracket need
not be a falling data piece (t_7_1's Q₁ lies on the rising piece (0, 0.01) m³/s, where the
pump's slope, 5.2 m/(m³/s), is below the system's, 276) and g(0) may lie below zero by the
levels' round-off:

    Q₁ = the smallest Q > δ at which g turns from + to −,

by brentq on the case's bracket (g(lo) > 0 > g(hi)), the residual's sign read at Q₁(1 ∓ 10⁻⁹),
and g shown positive at every flow of (δ, Q₁(1 − 10⁻⁹)] (``positive_after_balance``): on (0, ε]
g(Q) ≥ g(0) + Q (slope bound − k_lam) (``positive_below``'s laminar bound), positive beyond
δ = max(0, −g(0))/(slope bound − k_lam); from ε up to Q₁(1 − 10⁻⁹), ``positive_below``'s interval
cells. So the first turn of g from + to − lies within 10⁻⁹ of Q₁, relative, wherever the bracket
starts: the bracket only finds it. At the T2 line's exact tie δ = 0. On t_7_1 g(0) = −2⁻⁴⁸ m and
δ = 9.2·10⁻¹⁸ m³/s: any balance below δ lies within Qtol of zero flow, where g climbs from −2⁻⁴⁸ m
to positive values, a balance the pump leaves (as at *Above the tie*).

The forward roots (this derivation's brentq, written when the cases were added and compared to
their digits): two_maxima, 0.01456179 (stable, head 30.131 m), 0.02640236 (unstable) and
0.03168217 m³/s (stable); t_7_1, one, 0.00884987 m³/s (head 21.008 m). The solve's flows that
the proposal and D9 quote, 0.0145617898566 m³/s (proposal §4 *Left*) and 0.00884987 m³/s (§10,
D9), are compared with Q₁ to their digits only after the derivation, and agree.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq

from opensolve_pipe.models.components import Component
from opensolve_pipe.models.piping import PipeConnection
from opensolve_pipe.models.project import Project
from tests.reference import derivations as dv
from tests.reference import derivations_messages_a2 as dm
from tests.reference import element_laws as el
from tests.reference.case_format import crane_tee, reservoir
from tests.reference.line import Line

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


def r1_head(pl: dm.PumpLine) -> float:
    """m: R1's head, H_R1 = 2 m (``dm.H_R1``) on every line but a ``LevelLine``, whose R1 is at
    its own level h1 (module docstring, *Slice A's T2 and the typed tie*)."""
    return pl.h1 if isinstance(pl, LevelLine) else dm.H_R1


def system_head(pl: dm.PumpLine, q: float) -> float:
    """H_sys(Q) = (h2 − H_R1) + h_L1(Q) + h_L2(Q). On a ``dm.PumpLine`` h2 − H_R1 is the
    expression ``dm.static_rise`` evaluates, h2 − 2.0, so its value is the same to the bit."""
    rise = pl.h2 - r1_head(pl)
    return rise + pl.suction.head_loss(q, dm.NU) + pl.discharge.head_loss(q, dm.NU)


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
    = h2 + h_L2(Q), R2 (H_R1 ``r1_head``)."""
    h1 = r1_head(pl)
    return {
        "R1:port_1": h1,
        "PU:suction": h1 - pl.suction.head_loss(q, dm.NU),
        "PU:discharge": pl.h2 + pl.discharge.head_loss(q, dm.NU),
        "R2:port_1": pl.h2,
    }


# --------------------------------------------------------------------------- the first stable root


@dataclass(frozen=True)
class FirstRootCase:
    """A line R1 (2 m) → l1 → PU (s = 1) → l2 → R2 (h2) with two stable forward roots or more
    (module docstring, *The first stable root*)."""

    name: str
    points: Points
    h2: float
    l1: float
    l2: float
    bracket: tuple[float, float]
    """m³/s: the curve's falling data piece that holds the first stable root, brentq's bracket."""
    quoted: tuple[str, ...]
    """m³/s: the forward roots in flow order as the proposal or D9 quotes them ('' for a root
    they do not quote), compared to their digits."""

    @property
    def line(self) -> dm.PumpLine:
        return dm.PumpLine(self.points, self.h2, l1=self.l1, l2=self.l2)


_F5 = (0.0, 0.01, 0.02, 0.03, 0.04)


def _points(heads: Sequence[float]) -> Points:
    return tuple(zip(_F5, heads, strict=True))


FIRST_ROOT_CASES: tuple[FirstRootCase, ...] = (
    FirstRootCase(
        "two_maxima-2+2-32.0",
        SHAPES["two_maxima"],
        AT_SHUTOFF,
        2.0,
        2.0,
        (0.01, 0.02),
        ("0.01456179", "0.02640236", "0.03168217"),
    ),
    FirstRootCase(
        "hump-2+2-31.95",
        _points((30.0, 32.0, 29.0, 32.0, 20.0)),
        31.95,
        2.0,
        2.0,
        (0.01, 0.02),
        ("0.015888", "", "0.033061"),
    ),
    FirstRootCase(
        "high_second_peak-10+20-32.0",
        _points((30.0, 31.0, 29.0, 36.0, 20.0)),
        AT_SHUTOFF,
        10.0,
        20.0,
        (0.01, 0.02),
        ("0.01235223", "0.02531849", "0.03265823"),
    ),
    FirstRootCase(
        "late_peak_end-10+20-32.0",
        _points((30.0, 30.5, 29.0, 29.5, 34.0)),
        AT_SHUTOFF,
        10.0,
        20.0,
        (0.01, 0.02),
        ("0.01016493", "", ""),
    ),
    FirstRootCase(
        "droop_then_rise-10+20-31.5",
        SHAPES["droop_then_rise"],
        SHUTOFF_LESS_HALF,
        10.0,
        20.0,
        (0.01, 0.02),
        ("0.013118", "", "0.189"),
    ),
    FirstRootCase(
        "droop_then_rise-10+20-32.0",
        SHAPES["droop_then_rise"],
        AT_SHUTOFF,
        10.0,
        20.0,
        (0.01, 0.02),
        ("0.012016", "", "0.188"),
    ),
)
"""The lines pinned at their first stable root (module docstring; test inputs)."""

SIGN_STEP = 1.0e-9
"""Relative: the residual's sign is read at Q₁(1 − SIGN_STEP) and Q₁(1 + SIGN_STEP)."""


def residual(pl: dm.PumpLine) -> Callable[[float], float]:
    """g(Q) = s²H₀(Q/s) − H_sys(Q) on the suite's own laws."""
    s = pl.speed
    fit = el.head_fit(dm.curve(pl.points))
    return lambda q: s * s * fit.value(q / s) - system_head(pl, q)


def laminar_slope(pl: dm.PumpLine) -> float:
    """k_lam = 128 ν (l1 + l2)/(g π D⁴), m/(m³/s): H_sys(Q) = rise + k_lam Q in laminar flow
    (``derivations.friction_head_loss``'s docstring; ``positive_below`` checks it on the law)."""
    return 128.0 * dm.NU * (pl.l1 + pl.l2) / (dv.G * math.pi * dm.D**4)


def laminar_flow_limit() -> float:
    """m³/s: the flow at Re = RE_LAMINAR in the 0.1 m pipes (Re = 4Q/(π D ν))."""
    return dv.RE_LAMINAR * dm.NU * math.pi * dm.D / 4.0


@dataclass(frozen=True)
class Certificate:
    """How ``positive_below`` showed g > 0 on (0, top]."""

    epsilon: float
    """m³/s: the end of the laminar stretch where the slope bound holds."""
    slope_bound: float
    """m/(m³/s): the lower bound on (H(Q) − H(0))/Q over (0, ε]."""
    laminar_slope: float
    cells: int
    """The cells of [ε, top] whose interval bound came out positive."""


def positive_below(pl: dm.PumpLine, top: float) -> Certificate:
    """g > 0 at every flow of (0, top] (module docstring, *Nothing earlier*), else raises."""
    s = pl.speed
    xs = [s * x for x, _ in pl.points]
    pchip = PchipInterpolator([x for x, _ in pl.points], [h for _, h in pl.points])
    g = residual(pl)
    if g(0.0) < 0.0:
        raise ValueError("the static rise is above the shutoff head")
    epsilon = 0.5 * min(laminar_flow_limit(), xs[1], top)
    k_lam = laminar_slope(pl)
    law = pl.suction.head_loss(epsilon, dm.NU) + pl.discharge.head_loss(epsilon, dm.NU)
    if abs(law - k_lam * epsilon) > 1.0e-12 * law:
        raise ValueError(f"the system head is not laminar at {epsilon}: {law} against {k_lam}")
    c = pchip.c[:, 0]
    x_eps = epsilon / s
    slope_bound = s * float(c[2] - abs(c[1]) * x_eps - abs(c[0]) * x_eps * x_eps)
    if not slope_bound > k_lam:
        raise ValueError(f"near zero flow the pump may not lead: {slope_bound} <= {k_lam}")

    def pump(q: float) -> float:
        return s * s * float(pchip(q / s))

    cells = 0
    stops = sorted({epsilon, top, *(x for x in xs if epsilon < x < top)})
    for a, b in pairwise(stops):
        stack = [(a, b)]
        while stack:
            u, w = stack.pop()
            if min(pump(u), pump(w)) - system_head(pl, w) > 0.0:
                cells += 1
                continue
            if w - u < 1.0e-12 * top:
                raise ValueError(f"g is not shown positive on [{u}, {w}]")
            mid = 0.5 * (u + w)
            stack.extend(((u, mid), (mid, w)))
    return Certificate(epsilon, slope_bound, k_lam, cells)


def first_stable_root(case: FirstRootCase) -> RunningPoint:
    """Q₁, the smallest flow at which g turns from + to − (module docstring), by brentq on the
    case's bracket, its sign read on both sides, and g shown positive below the bracket."""
    pl = case.line
    s = pl.speed
    lo, hi = case.bracket
    data = [(s * x, s * s * h) for x, h in pl.points]
    pieces = list(pairwise(data))
    if not any((a[0], b[0]) == (lo, hi) and b[1] < a[1] for a, b in pieces):
        raise ValueError(f"{case.bracket} is not a falling piece of the curve")
    g = residual(pl)
    if not g(lo) > 0.0 > g(hi):
        raise ValueError(f"no sign change on {case.bracket}: {g(lo)}, {g(hi)}")
    q = float(brentq(g, lo, hi, xtol=1.0e-16, rtol=1.0e-15, maxiter=500))
    if not g(q * (1.0 - SIGN_STEP)) > 0.0 > g(q * (1.0 + SIGN_STEP)):
        raise ValueError(f"g does not turn from + to - at {q}")
    positive_below(pl, lo)
    fit = el.head_fit(dm.curve(pl.points))
    sys_slope = (system_head(pl, q + SLOPE_STEP) - system_head(pl, q - SLOPE_STEP)) / (
        2.0 * SLOPE_STEP
    )
    return RunningPoint(q, s * s * fit.value(q / s), s * fit.slope(q / s), sys_slope)


def system_head_rises(pl: dm.PumpLine, top: float, n: int = 20001) -> bool:
    """H_sys sampled at n flows on [0, top] never falls (the monotonicity ``positive_below`` and
    the bracket's uniqueness rest on), and rises from each sample to the next."""
    heads = [system_head(pl, float(q)) for q in np.linspace(0.0, top, n)]
    return all(b > a for a, b in pairwise(heads))


# --------------------------------------------------------------------------- the closed tie

TIE_SHUTOFF = 30.0
"""m: H₀(0), the first head of every tie curve (a test input), and the families' 30 in R2's
level H_R1 + s·s·30."""
ABOVE = 1.0e-6
"""m: the static rise above the shutoff head of each tie's companion line (module docstring,
*Above the tie*)."""


@dataclass(frozen=True)
class TieCase(FirstRootCase):
    """A ``FirstRootCase`` at speed s whose R2 is at the families' level H_R1 + s·s·30 m, the
    static rise the shutoff head to the bit (module docstring, *The closed tie*). ``quoted``
    holds this derivation's own forward roots, to 8 decimals."""

    speed: float

    @property
    def line(self) -> dm.PumpLine:
        return dm.PumpLine(self.points, self.h2, speed=self.speed, l1=self.l1, l2=self.l2)

    @property
    def above(self) -> dm.PumpLine:
        """The same line with R2 at (H_R1 + s·s·30) + ABOVE, as the families add an offset."""
        return dm.PumpLine(self.points, self.h2 + ABOVE, speed=self.speed, l1=self.l1, l2=self.l2)


def tie_case(
    name: str, heads: Sequence[float], speed: float, l1: float, l2: float, quoted: tuple[str, ...]
) -> TieCase:
    """R2 at H_R1 + s·s·30 (the families' expression, offset 0); the bracket the falling data
    piece (s·0.01, s·0.02)."""
    return TieCase(
        name,
        _points(heads),
        dm.H_R1 + speed * speed * TIE_SHUTOFF,
        l1,
        l2,
        (speed * _F5[1], speed * _F5[2]),
        quoted,
        speed,
    )


TIE_CASES: tuple[TieCase, ...] = (
    tie_case(
        "rl_48-s0.8-10+20", (30.0, 31.87, 24.78, 33.83, 11.36), 0.8, 10.0, 20.0, ("0.01000562",)
    ),
    tie_case(
        "rl_49-s1.0-10+20", (30.0, 32.91, 29.27, 30.09, 18.46), 1.0, 10.0, 20.0, ("0.01507311",)
    ),
    tie_case(
        "rl_298-s1.0-2+2",
        (30.0, 31.76, 25.54, 33.97, 22.5),
        1.0,
        2.0,
        2.0,
        ("0.01337634", "0.02549833", "0.03516543"),
    ),
    tie_case(
        "rl_110-s0.8-2+2",
        (30.0, 32.43, 29.99, 30.71, 13.88),
        0.8,
        2.0,
        2.0,
        ("0.01453945", "0.02025631", "0.02462950"),
    ),
    tie_case("rl_256-s0.8-2+2", (30.0, 31.76, 26.18, 28.11, 24.34), 0.8, 2.0, 2.0, ("0.01087298",)),
    tie_case(
        "rl_415-s0.8-2+2",
        (30.0, 32.47, 29.63, 32.62, 17.4),
        0.8,
        2.0,
        2.0,
        ("0.01373647", "0.01849953", "0.02655219"),
    ),
    tie_case(
        "dip_higher_peak-s0.9-2+2",
        (30.0, 33.2, 29.4, 34.1, 18.0),
        0.9,
        2.0,
        2.0,
        ("0.01537817", "0.02054049", "0.03077794"),
    ),
)
"""The closed ties (module docstring; test inputs)."""


def near_zero_balance_bound(case: TieCase) -> float:
    """m³/s: above the tie, g(Q) ≥ Q (slope bound − k_lam) − ABOVE on (0, ε] (``positive_below``
    on the tie line, whose g is the companion's + ABOVE), so the companion's g is positive from
    ABOVE/(slope bound − k_lam) to ε: any balance near zero flow lies below that flow."""
    certificate = positive_below(case.line, case.bracket[0])
    return ABOVE / (certificate.slope_bound - certificate.laminar_slope)


# --------------------------------------------------------------------------- slice A: T2 and t_7_1


@dataclass(frozen=True)
class LevelLine(dm.PumpLine):
    """``dm.PumpLine`` with R1 at level h1 (elevation 0) in place of 2 m and, with ``rungs`` > 0,
    the review's Crane-tee ladder of that many rungs beside it in the same project (``ladder``;
    module docstring, *Slice A's T2 and the typed tie*). With h1 2 m and no rungs its project is
    ``dm.PumpLine``'s."""

    h1: float = dm.H_R1
    rungs: int = 0

    def project(self) -> Project:
        line = super().project()
        components: list[Component] = [
            reservoir("R1", 0.0, self.h1) if c.id == "R1" else c for c in line.components
        ]
        connections = list(line.connections)
        if self.rungs:
            rung_components, rung_connections = ladder(self.rungs)
            components += rung_components
            connections += rung_connections
        return line.model_copy(update={"components": components, "connections": connections})


LADDER_RESERVOIRS: tuple[tuple[str, float], ...] = (
    ("R3", 10.0),
    ("R4", 0.0),
    ("R5", 8.0),
    ("R6", 1.0),
)
"""(id, level m): the ladder's own reservoirs, at elevation 0 (test inputs)."""
LADDER_RUNGS = 40
"""The rungs of the ladder beside the T2 line (proposal §10, *Cost*: "the two_maxima tie line
beside a 40-rung Crane ladder")."""


def ladder(rungs: int) -> tuple[list[Component], list[PipeConnection]]:
    """The slice-A review's ladder (a test input): two rails of ``rungs`` Crane tees each
    (lossModel 'crane'), A: R3 → TA0 (10 m) → A0 → TA1 → A1 → … → TAE (10 m) → R4, and B: R5 → TB0
    (10 m) → B0 → … → TBE (10 m) → R6, the rail pipe between tees i and i + 1 3 + (i mod 5) m on
    A and 4 + (i mod 3) m on B, and rung i, G_i (5 + (i mod 7) m), from A_i's branch to B_i's. Every
    pipe is ``line.Line``'s: 0.1 m bore, roughness 4.5·10⁻⁵ m, no fittings. The ports' nominal
    size is the bore (the Port model: "the solver uses the inner diameter of the connected
    pipe")."""
    components: list[Component] = [
        reservoir(cid, 0.0, level, nominal_size=dm.D) for cid, level in LADDER_RESERVOIRS
    ]
    connections: list[PipeConnection] = []
    for i in range(rungs):
        components += [crane_tee(f"A{i}", 0.0, dm.D), crane_tee(f"B{i}", 0.0, dm.D)]
        rung = Line(dm.D, 5.0 + i % 7)
        connections.append(rung.connect(f"G{i}", f"A{i}:branch", f"B{i}:branch"))
    end = Line(dm.D, 10.0)
    connections.append(end.connect("TA0", "R3:port_1", "A0:run_inlet"))
    connections.append(end.connect("TB0", "R5:port_1", "B0:run_inlet"))
    for i in range(rungs - 1):
        rail_a, rail_b = Line(dm.D, 3.0 + i % 5), Line(dm.D, 4.0 + i % 3)
        connections.append(rail_a.connect(f"TA{i + 1}", f"A{i}:run_outlet", f"A{i + 1}:run_inlet"))
        connections.append(rail_b.connect(f"TB{i + 1}", f"B{i}:run_outlet", f"B{i + 1}:run_inlet"))
    connections.append(end.connect("TAE", f"A{rungs - 1}:run_outlet", "R4:port_1"))
    connections.append(end.connect("TBE", f"B{rungs - 1}:run_outlet", "R6:port_1"))
    return components, connections


def sections(project: Project) -> list[frozenset[str]]:
    """The project's components grouped by the connections between them (each component joins
    its own ports): the network's connected parts, in order of their first component. A part
    exchanges no flow with another, so with a fixed head of its own its steady state is its own."""
    parent = {c.id: c.id for c in project.components}

    def root(cid: str) -> str:
        while parent[cid] != cid:
            parent[cid] = parent[parent[cid]]
            cid = parent[cid]
        return cid

    for link in project.connections:
        parent[root(link.from_component_id)] = root(link.to_component_id)
    parts: dict[str, set[str]] = {}
    for c in project.components:
        parts.setdefault(root(c.id), set()).add(c.id)
    return [frozenset(part) for part in parts.values()]


T_7_1: Points = ((0.0, 19.7), (0.01, 21.01), (0.02, 15.14), (0.03, 19.86), (0.04, 0.59))
"""(m³/s, m) at rated speed: the curve of the review's line t_7_1 (a test input)."""
T_7_1_R1 = 5.711
"""m: R1's level on t_7_1, as typed (a test input)."""
T_7_1_R2 = 25.411
"""m: R2's level on t_7_1, as typed (a test input)."""

CLOSED_TIE_ULPS = 8
CLOSED_TIE_HEAD = 1.0e-9
"""m: CLAUDE.md D9 (*The first crossing at the scanned flows*): T3's closed tie band about the
shutoff head is max(8 ulp of s²H₀(0), 10⁻⁹ m)."""


def closed_tie_band(shutoff: float) -> float:
    """m: D9's band, max(CLOSED_TIE_ULPS ulp of s²H₀(0), CLOSED_TIE_HEAD)."""
    return max(CLOSED_TIE_ULPS * math.ulp(shutoff), CLOSED_TIE_HEAD)


@dataclass(frozen=True)
class SliceACase:
    """A line whose answer slice A changed and that had no reference case (proposal §4 *Left*,
    TRACEABILITY-4; module docstring, *Slice A's T2 and the typed tie*)."""

    name: str
    line: LevelLine
    bracket: tuple[float, float]
    """m³/s: brentq's bracket, g(lo) > 0 > g(hi) (a test input; ``first_turn`` shows the root it
    holds is the first turn of g from + to −, wherever the bracket starts)."""
    quoted: tuple[str, ...]
    """m³/s: this derivation's forward roots in flow order, to 8 decimals."""
    published: str
    """m³/s: the solve's flow as the proposal (§4 *Left*, §10) or D9 quotes it, compared with
    the derivation's Q₁ to its digits."""


TWO_MAXIMA_TIE = LevelLine(SHAPES["two_maxima"], dm.H_R1 + TIE_SHUTOFF, l1=2.0, l2=2.0)
"""The two_maxima line at the tie, R2 = R1 + 30 m (32 m), 2 m + 2 m of pipe."""
T_7_1_LINE = LevelLine(T_7_1, T_7_1_R2, l1=2.0, l2=100.0, h1=T_7_1_R1)
"""t_7_1: R1 5.711 m → 2 m → PU (s = 1) → 100 m → R2 25.411 m."""

SLICE_A_CASES: tuple[SliceACase, ...] = (
    SliceACase(
        "two_maxima-2+2-32.0-ladder40",
        replace(TWO_MAXIMA_TIE, rungs=LADDER_RUNGS),
        (0.01, 0.02),
        ("0.01456179", "0.02640236", "0.03168217"),
        "0.0145617898566",
    ),
    SliceACase(
        "two_maxima-2+2-32.0-alone",
        TWO_MAXIMA_TIE,
        (0.01, 0.02),
        ("0.01456179", "0.02640236", "0.03168217"),
        "0.0145617898566",
    ),
    SliceACase("t_7_1-2+100", T_7_1_LINE, (0.001, 0.01), ("0.00884987",), "0.00884987"),
)
"""Slice A's T2 line beside a ladder and alone, and the typed tie t_7_1 (module docstring; test
inputs)."""

T_7_1_ABOVE = replace(T_7_1_LINE, h2=T_7_1_R2 + ABOVE)
"""t_7_1 with R2 10⁻⁶ m higher (25.411 + 10⁻⁶ as double precision rounds it)."""


@dataclass(frozen=True)
class TurnCertificate(Certificate):
    """How ``positive_after_balance`` showed g > 0 on (δ, top]."""

    zero_flow: float
    """m: g(0) = s²H₀(0) − (h2 − h1); 0 at an exact tie, below 0 where the levels' doubles put
    the static rise above the shutoff head."""
    delta: float
    """m³/s: g > 0 at every flow of (δ, top]; 0 where g(0) ≥ 0."""
    top: float


def positive_after_balance(pl: dm.PumpLine, top: float) -> TurnCertificate:
    """g > 0 at every flow of (δ, top] (module docstring, *Slice A's T2 and the typed tie*), else
    raises. ``positive_below``'s bounds, with g(0) allowed below zero: on (0, ε], g(Q) ≥ g(0) +
    Q (slope bound − k_lam), positive beyond δ = max(0, −g(0))/(slope bound − k_lam); from ε to
    top, its interval cells."""
    s = pl.speed
    xs = [s * x for x, _ in pl.points]
    pchip = PchipInterpolator([x for x, _ in pl.points], [h for _, h in pl.points])
    g = residual(pl)
    zero_flow = g(0.0)
    epsilon = 0.5 * min(laminar_flow_limit(), xs[1], top)
    k_lam = laminar_slope(pl)
    law = pl.suction.head_loss(epsilon, dm.NU) + pl.discharge.head_loss(epsilon, dm.NU)
    if abs(law - k_lam * epsilon) > 1.0e-12 * law:
        raise ValueError(f"the system head is not laminar at {epsilon}: {law} against {k_lam}")
    c = pchip.c[:, 0]
    x_eps = epsilon / s
    slope_bound = s * float(c[2] - abs(c[1]) * x_eps - abs(c[0]) * x_eps * x_eps)
    if not slope_bound > k_lam:
        raise ValueError(f"near zero flow the pump may not lead: {slope_bound} <= {k_lam}")
    delta = max(0.0, -zero_flow) / (slope_bound - k_lam)
    if not delta < epsilon:
        raise ValueError(f"g is not shown positive near zero flow: {delta} >= {epsilon}")

    def pump(q: float) -> float:
        return s * s * float(pchip(q / s))

    cells = 0
    stops = sorted({epsilon, top, *(x for x in xs if epsilon < x < top)})
    for a, b in pairwise(stops):
        stack = [(a, b)]
        while stack:
            u, w = stack.pop()
            if min(pump(u), pump(w)) - system_head(pl, w) > 0.0:
                cells += 1
                continue
            if w - u < 1.0e-12 * top:
                raise ValueError(f"g is not shown positive on [{u}, {w}]")
            mid = 0.5 * (u + w)
            stack.extend(((u, mid), (mid, w)))
    return TurnCertificate(epsilon, slope_bound, k_lam, cells, zero_flow, delta, top)


def first_turn(case: SliceACase) -> tuple[RunningPoint, TurnCertificate]:
    """Q₁, the smallest flow above δ at which g turns from + to − (module docstring): brentq on
    the case's bracket, the residual's sign read on both sides, and g shown positive at every flow
    of (δ, Q₁(1 − SIGN_STEP)]."""
    pl = case.line
    s = pl.speed
    lo, hi = case.bracket
    g = residual(pl)
    if not g(lo) > 0.0 > g(hi):
        raise ValueError(f"no sign change on {case.bracket}: {g(lo)}, {g(hi)}")
    q = float(brentq(g, lo, hi, xtol=1.0e-16, rtol=1.0e-15, maxiter=500))
    if not g(q * (1.0 - SIGN_STEP)) > 0.0 > g(q * (1.0 + SIGN_STEP)):
        raise ValueError(f"g does not turn from + to - at {q}")
    certificate = positive_after_balance(pl, q * (1.0 - SIGN_STEP))
    fit = el.head_fit(dm.curve(pl.points))
    sys_slope = (system_head(pl, q + SLOPE_STEP) - system_head(pl, q - SLOPE_STEP)) / (
        2.0 * SLOPE_STEP
    )
    return RunningPoint(q, s * s * fit.value(q / s), s * fit.slope(q / s), sys_slope), certificate
