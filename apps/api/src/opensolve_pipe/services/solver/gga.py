"""Global Gradient Algorithm inner solve (Todini & Pilati 1988), sparse (design §4).

Unknowns: the EGL H at free nodes and the flow Q on every Newton link. With A12 the
link-node incidence (−1 at a link's start node, +1 at its end node, free nodes only), A10·H0
the fixed-head contribution and D = diag(dh/dQ), each Newton step solves

    energy      e = h(Q) + A12 H + A10 H0                 (= h − (H_start − H_end))
    continuity  c = A21 Q − q_demand,   A21 = A12ᵀ        (inflow − demand at each node)
    (A21 D⁻¹ A12) dH = c − A21 D⁻¹ e,   dQ = −D⁻¹ (e + A12 dH)

The Schur matrix A21 D⁻¹ A12 is a weighted graph Laplacian grounded at the fixed-head nodes,
symmetric positive definite on every part of the network that reaches a fixed head (an active
PRV or PSV adds a non-symmetric coupling, below). It is assembled with scipy.sparse and solved
with SuperLU (``scipy.sparse.linalg.splu``), which raises on an exactly singular matrix: the
step then fails with a message. (``spsolve`` would instead emit a MatrixRankWarning and return
NaN, and a warning is subject to the process-wide warning filters, which other libraries
change: wntr, imported by the reference suite, turns this one into an exception.)

Head-offset links (branch legs, valves with K = 0; design §2.4: h does not depend on the
link's own flow, so dh/dQ = 0) are not Newton unknowns. Each group of nodes joined by offset
links (one branch component's center and ports, or an ideal valve's two ports) becomes one
head unknown with H_node = H_root − shift_node, the shifts set by the offsets, and the
offset-link flows follow from continuity inside the group after every step. This is the
offset law itself, imposed exactly. It replaces the Jacobian floor of design §4.4 for these
links: a zero-slope link needs a floor that is small next to the slopes in series with it (or
Newton stalls; a network-wide floor such as 1e-6 × the median pipe slope exceeds the slope of
a large, low-loss main) and not too stiff next to the rest of the network (or the Schur
matrix loses its accuracy when pipe slopes already span ten or more orders of magnitude); no
single floor does both in every network. A branch leg's offset is K v_ref|v_ref|/(2g) with K
a tangent line in the flow split set by the outer loop and v_ref from the current iterate, so
the shifts are re-evaluated after every Newton step. The part of an offset that grows with
the leg's own flow (``HeadOffsetLaw.own_slope``) is added to the Jacobian slope of the pipe in
series with the leg, which is exact for that part: the pipe's energy residual contains the
offset through the merged head. Only the dependence on other links' flows is lagged (a
fixed-point update the converged state satisfies). Lagging the own-flow part too diverges
when a branch's velocity head, which the Crane K contains, dominates its path loss (a
manifold of short branches).

Control valves in their active states (design §4, EPANET 2.2's scheme):
- FIXED_FLOW (active FCV, or a speed-controlled pump holding its flow setpoint, CLAUDE.md
  D11): the link is cut; its flow q is a demand at the start node and a supply at the end node
  (EPANET 2.2 hydcoeffs.c:1069-1084, fcvcoeff).
- FIXED_DOWNSTREAM_HEAD (active PRV): the end node is held at the setpoint head; the link's
  flow is whatever leaves that node through its other links, recomputed from the current flows
  after every step and passed to the start node as a demand (hydcoeffs.c:965-981, prvcoeff:
  Y = Q + Xflow[n2]). FIXED_UPSTREAM_HEAD (active PSV) is the mirror image (hydcoeffs.c:
  1018-1033). The held head includes the port's velocity head from the current flow
  (``LinkState.head``).
These links do not connect heads. A held node grounds its part of the network. The held
node's flow balance is not lagged in the Newton step: a PRV or PSV passes exactly the flow of
the pipe on its held port (each port has one connection), so its other port's continuity row
carries that pipe's flow, which makes the Schur matrix non-symmetric (SuperLU solves it as a
general sparse matrix). EPANET evaluates the same flow from the previous iterate; both converge
to the same solution, but the lag converges only linearly, and slowly when most of the flow a
valve passes returns to its held node around a loop (a PRV in a pump loop whose only other
anchor is a high-resistance connection to a reservoir).

Parts of the network that reach no fixed (or held) head through NORMAL links are removed
before solving: their links carry no flow and their nodes get no head. A control valve whose
upstream (FCV, PRV) or downstream (FCV, PSV) side is such a part cannot pass its flow: it is
"starved" and treated as closed for this solve, and reported so that the outer loop closes it.
If that part instead touches another active control valve, the pressure between the two is
undetermined (two controls in series with nothing fixing the pressure between them): the
solve is reported as not converged, naming both.

A part that reaches no fixed head cannot always sit at zero flow: a running pump in a loop of
open pipes adds its shutoff head around the loop at zero flow, and an active FCV with both ports
in the part forces its flow around it. Its flows are then determined, but its pressure level is
not (nothing in the part fixes a pressure). Such a part is "floating": it is solved with one of
its nodes held at an arbitrary reference head (0 m), so its flows and head differences are
exact and its absolute heads are not results (``GgaResult.floating_sections``). A part can sit
at zero flow if its links' zero-flow heads h(0) close up around every loop (``ZERO_FLOW_HEAD_TOL``).

A held node fixes a head, but the flow its valve passes is only determined if that flow can
leave the part, directly or through other valves, towards a fixed-head node: when the valve's
other port lies in the same part and no fixed head reaches it (an active PSV as the only anchor
of a pump loop), any flow around the loop holds the setpoint and the solve is not attempted
(``undetermined_links``; the outer loop opens or closes the valve, EPANET 2.2's badvalve).

Assigned flows (TSD §4.8) are nodal demands: an assigned-flow node's flow leaves the network at
its port (a supply enters it), so its continuity row reads inflow − demand = 0, as a FIXED_FLOW
link's demand and supply do. They change three of the rules above, since a part holding a
nonzero assigned flow cannot sit at zero flow:
- a part that no fixed head reaches and that holds assigned flows is never removed as isolated:
  if they sum to zero (to the continuity tolerance) it is floating, solved like a pump loop;
  otherwise no steady state carries them (EPANET's "system disconnected"), and the part is
  "disconnected" (``GgaResult.disconnected_sections``): it is left out of the solve, the rest of
  the network solved, and the outer loop either re-opens an element that connects it or reports
  the solve as not converged, naming its nodes;
- a control in a fixed mode whose supply or outlet side is such a part is not starved: the flows
  it and the nodes fix meet there with nothing to fix a pressure, so the solve is not attempted
  and names them (``undetermined_links``, ``undetermined_nodes``), as for two controls in
  series: they hold no steady state unless the flows balance, and then the pressure there is
  undetermined.

Reference: Todini, E., and S. Pilati, "A gradient algorithm for the analysis of pipe
networks", in Computer Applications in Water Supply, Vol. 1, Wiley, 1988, 1-20.
"""

import itertools
import math
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu

from .budget import check_budget
from .elements import (
    HeadOffsetArrays,
    HeadOffsetLaw,
    PipeConnectionLaw,
    QuadraticLossLaw,
    ValveLaw,
)
from .network import (
    HEAD_FIXING_MODES,
    LinkKind,
    LinkLaw,
    LinkMode,
    LinkState,
    SolverLink,
    SolverNetwork,
    law_of,
)
from .orifice import OrificeLaw

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]

JACOBIAN_FLOOR_RELATIVE = 1.0e-6
"""Newton links other than pipes whose slope dh/dQ is zero or tiny (a valve with K > 0 at
Q = 0, a flat or rising stretch of a pump curve) use max(dh/dQ, floor) in the Jacobian only,
with floor = 1e-6 × the summed slope of the pipe connections at the link's two end nodes, in
the current iterate: such a link runs between free nodes in series with those pipes, so Newton
contracts its residual by about floor / (floor + series slope) per step, and its weight in the
Schur matrix stays within 1e6 of its neighbours'. Links whose slope is exactly zero by
construction (ideal valves, branch legs) are head offsets instead (module docstring). Pipe
connections are never floored; their slope is positive by construction (the laminar law at
small flows)."""
JACOBIAN_FLOOR_ABSOLUTE = 1.0e-12
"""s/m². Lower bound of every Jacobian slope (a guard against division by zero only)."""
CONTINUITY_RTOL = 1.0e-9
CONTINUITY_ATOL = 1.0e-14
"""m³/s. Converged only if |inflow − demand| ≤ CONTINUITY_RTOL·Q_scale + CONTINUITY_ATOL at
every node and summed over the nodes of every component (a valve's two ports, a branch's
center and ports: the balance a user checks from the connection flows, which per-node residuals
of opposite sign could otherwise double), and the last flow change max|dQ| ≤
tolerance·Q_scale + CONTINUITY_ATOL, where
Q_scale = max|Q| of the current iterate. The initial guess never sets the scale: 1 ft/s in a
large-bore pipe can exceed the solved flows by orders of magnitude, and a scale taken from it
stops Newton early (dead-end flows then carry the linear solve's error). The absolute floor
lets a network whose solved flows are all zero converge."""
ENERGY_TOL = 1.0e-7
"""m. Converged only if |h(Q) − (H_start − H_end)| ≤ ENERGY_TOL + ENERGY_ROUNDOFF × the
largest of |H_start|, |H_end| and |h(Q)| on every link (``energy_tolerances``)."""
ENERGY_ROUNDOFF = 4.0 * float(np.finfo(np.float64).eps)
"""The energy stop test's allowance for round-off, relative to the largest of a link's end
heads and its loss (method 1.2.0; proposal vfd-slice2-discharge-pressure.md §2.11.10, fix (b),
the owner's answer Q9 (a) of 2026-10-24). Double precision holds a head H to one unit in the
last place, which lies between ε|H|/2 and ε|H| (ε = 2⁻⁵², the machine epsilon), and the
residual subtracts heads of that size: from |H| = 2²⁹ m (about 5.4e8 m) one unit, 2⁻²³ m, is
larger than ENERGY_TOL, so ENERGY_TOL alone can be out of reach there, and Newton then stalls
at that floor until the iteration limit (an inner solve with EGLs up to 7.0e8 m stuck at
1.19e-7 to 2.38e-7 m for 91 iterations, proposal §2.11.10, defect 2). 4ε|x| is at least four
units in the last place of x. It exceeds ENERGY_TOL only where that largest value exceeds
ENERGY_TOL / (4ε), about 1.13e8 m; at heads of 1e3 m it is 8.9e-13 m."""

ZERO_FLOW_RTOL = 1.0e-12
"""Relative threshold below which a solved flow is reported as exactly zero. A flow of
1e-12 · max|Q| is still resolved to about four digits where it meets the largest flow (double
precision, ε ≈ 2.2e-16). The solver's continuity tolerance (CONTINUITY_RTOL = 1e-9) is a
convergence test, not the flow resolution, so it would wrongly hide real flows between 1e-12
and 1e-9 · max|Q|. Dead ends do not rely on this threshold: the linear solve's error can leave
them flows near 1e-12 · max|Q| when large-bore stubs make the network ill-conditioned (the
200-tee review case in tests/unit/test_gga.py), so they are zeroed by topology instead."""
ZERO_FLOW_HEAD_TOL = 1.0e-9
"""m. A part of the network that reaches no fixed head can carry zero flow only if the
zero-flow heads h(0) of its open links (−s²H₀(0) across a running pump, the cracking head
across an open check valve, 0 for pipes, branch legs and other valves) add up to zero around
every loop; this is the slack of that test (round-off of the heads added along a loop)."""
FLOATING_REFERENCE_HEAD = 0.0
"""m. The arbitrary head held at the first node of a floating part (module docstring)."""
CHECK_ITERATIONS = 10
"""Iterations within which the last finite iterate is kept for a status check after a failed
solve (``GgaResult.check_heads``): EPANET 2.2 checks its control valves' statuses at every
iteration and other statuses up to MaxCheck = 10 iterations (hydsolver.c:148-187; MAXCHECK,
input1.c:37), so an active valve whose setting cannot hold leaves its active state early, before
the iteration diverges; this solver keeps the statuses fixed during an inner solve, and the
outer loop applies the rules to this early iterate instead (``status._open_bad_valves``)."""

STEADY_DECLINE_ITERATIONS = 10
"""An inner solve stopped at its iteration limit counts as still converging steadily
(``steady_decline``; proposal loose-ends.md §3 CS-3) only if its largest flow change fell in
each of its last STEADY_DECLINE_ITERATIONS iterations, every change finite and above 0: an
exact cycle of up to this many iterations has, in every period, a change at least as large as
the one before; an iteration stalled at the round-off of its flows repeats one change (measured:
two solves repeated one change, 7.05e-11 and 7.92e-11 m³/s, a ratio of exactly 1, from their
29th and 19th iterations to their 100th, and over the last 30 of 1,000), and changes that differ
only by round-off, in an order as likely as any other, fall eleven times in a row with chance
1/11! (one of the 11! orders of eleven distinct values). However slowly a change falls, the
test holds: the PRV of loose-ends.md §3 CS-3 on a 0.05 m spool from a tank at 1,000 m, whose
change falls by 0.991 to 0.993 in each of its last iterations before 1,000, converges in 1,842,
more than Maximum iterations allows. The rule needs eleven flow changes, so it never holds at
Maximum iterations 10, the schema's smallest value (ten changes). Its fourth test asks the same of
the largest energy residual of the same iterates (``steady_decline``): fuzz seed 898 at Maximum
iterations 22, its flow change within its stop tolerance, repeats one residual, 6.12e-5 m, and
never converges."""
STEADY_DECLINE_REMAINING = 0.25
"""…and if the change the decline has still to make, estimated as for a contraction (each
change at most r times the one before, r the largest of those ratios: at most r / (1 − r) × the
last change in all), is at most this fraction of the iterate's largest flow: the iterate is
close to where it converges; or, farther from it, if the decline is slow and steady
(STEADY_DECLINE_SLOW). Newton's step on a quadratic law far from its root halves the flow
(r = 0.5, so the estimate is the last change, about the flow itself): measured on three solves
that came back from flows of 6.3e11 to 5.7e15 m³/s by halving for ten iterations and then
diverged, estimates of 1.0, 1.0 and 1.5 times their largest flow, four times this bound and
more. The PRV of loose-ends.md §3 CS-3 on a 0.1 m spool from a tank at 200 m (ratio 0.982) and
on a 0.08 m spool set to 49,000 Pa (0.984), both converging, give 0.098 and 0.138 at 100
iterations."""
STEADY_DECLINE_SLOW = 0.75
"""…the decline that STEADY_DECLINE_REMAINING lets pass far from where it converges (proposal
solver-limits.md §3 D2): every ratio of a change to the one before at least this value, and the
smallest at least the square of the largest (STEADY_DECLINE_SPREAD). A term taken from the
previous iterate (an active PRV's velocity head, loose-ends.md §3 CS-3) contracts slowly and
steadily from far away, its remaining change about the whole flow: two PRVs in series on 0.3 m
spools fall by 0.955 with 0.997 of the flow left and converge in 373 further iterations from
the same start, two in parallel on 0.1 m spools by 0.984 with 1.0 left and converge in 724, and
CS-3's PRV on a 0.05 m spool from a tank at 1,000 m by 0.988 with 0.267 left, in 1,842. Before
this, the words on all three said that the status updates keep returning to their state. Halving
windows (ratios about 0.5, the solves of STEADY_DECLINE_REMAINING that then diverged) stay out,
with a margin: 29 windows of ratios between 0.6 and 0.75 also converged. Measured with the rule
(the design and the review of D2): no window it newly lets pass belongs to an inner solve that
does not converge, 180 of 180 limit-stops in a targeted sample of 1.6.6's samples whose last
changes fall ten times, and 79 of 79 in a sweep of 336 PRV, PSV, series and parallel solves at
limits 30 and 100, each solved again from the same start to 5,000 or 30,000 iterations. Its
estimate of further iterations (``SteadyDecline.further``) can be short: up to 1.37 times in
that sweep (a 0.03 m spool set to 49,000 Pa estimates 2,049 at 100 and needs 2,814; a 0.1 m
spool at 30, 745 and 959); the words say what the declines would need at those rates and that
more iterations may let the solve converge, which stays true, and never that the estimate is
enough. Windows whose ratios lie within a part in 1e5 of 1 pass too (a constructed one of
0.99999 estimates 306,975); their fall over ten iterations can be smaller than one three-digit
step, which the words still print as a fall (``status._converging_words``, D6a)."""
STEADY_DECLINE_FLOOR = 0.5
"""…and if the decline points to zero rather than to a floor: the limit that Aitken's Δ²
extrapolation gives from the window's first, middle and last changes d₀, d₅ and d₁₀,
(d₀ d₁₀ − d₅²) / (d₀ − 2 d₅ + d₁₀), is at most this fraction of the last change (0 for a
geometric decline, below 0 for one that speeds up; where the middle change lies at or above the
mean of the other two the extrapolation has no floor, and the test holds). A decline towards a
small cycle has its ratios rising towards 1 and an extrapolated floor near its last change. The
fourth test of ``steady_decline`` asks the same of the largest energy residual: fuzz seed 898's
at Maximum iterations 19, its flow change within its stop tolerance, extrapolates to 0.999 of
its last value, 1.88e-3 m against its link's tolerance of 1.47e-7 m, and the solve then stalls
with that residual between 6.84e-5 and 1.22e-4 m and never converges (at Maximum iterations 22
the largest residual, 6.12e-5 m, lies on a link whose tolerance is 5.26e-4 m, while another
link fails its own)."""

STEADY_DECLINE_SPREAD = 2.0
"""The estimate of further iterations (``SteadyDecline.further``) counts a quantity only where
its window's rate is steady: ln r_min / ln r_max at most this value, r_min and r_max the smallest
and the largest ratio of a value to the one before in the window (r_min ≥ r_max², both below 1),
so that the iterations the two rates would need from the last value to its tolerance,
ln(tolerance / last) / ln r, agree within this factor. A flow window that falls by about half in
each of eight iterations and then to 0.349 and to 0.992 of the one before (fuzz seed 1289 at
Maximum iterations 12, proposal loose-ends.md §3 CS-3) would give 1,749 at its largest ratio,
where its solve needed 2; its smallest ratio is far below the square of its largest, and it gets
none. Beside a flow change within its stop tolerance, the energy residual's fall counts in the
fourth test of ``steady_decline`` only at a steady rate, so that the words there always give its
estimate. The requirement leaves out the first inner solve of fuzz seed 2909 at Maximum iterations
16, whose residual falls to 0.04 to 0.16 of the one before and then to 0.39 (0.04 < 0.39²): it
stalls at the round-off of heads near 3e9 m, between 1.72e-5 and 2.96e-5 m against its tolerance of
2.56e-6 m, and never converges. It does not leave out every such solve that never converges: the
same inner solve at 15, its residual falling to 0.0309 to 0.161 of the one before (0.0309 ≥ 0.161²),
counts, with an estimate of 5 (round 4's review of CS-3, G1; measured over every limit below,
``steady_decline``). In the 8,000 projects at the limits measured below it leaves out 20 more at the
projects' Tolerance of 1e-9 that converged 1 to 4 iterations later, and in 1,200 of them 8, 12 and
14 at Tolerance 1e-5, 1e-4 and 1e-3 that converged 1 to 13 later."""


@dataclass(frozen=True)
class SteadyDecline:
    """An inner solve that stopped at its iteration limit while still converging steadily
    (``steady_decline``)."""

    limit: int
    """The iteration limit it reached (``max_iterations``)."""
    changes: tuple[float, ...]
    """Its largest flow change in each of its last STEADY_DECLINE_ITERATIONS + 1 iterations,
    m³/s, oldest first (each one, but the first, a fall from the one before)."""
    ratio: float
    """The largest ratio of one of those changes to the one before (below 1)."""
    stop: float
    """m³/s. The largest flow change its stop test allows at its last iterate, tolerance ×
    the iterate's largest flow + CONTINUITY_ATOL (``_solve_gga``): below the last change, or at
    or above it where the energy residual still falls steadily (``energies``)."""
    further: int | None
    """The iterations the declines would need at their rates to bring each quantity still
    outside its tolerance at the last iterate within it, the larger of: for the flow change,
    where it is above ``stop``, ⌈ln(stop / last) / ln(ratio)⌉; for the largest energy residual,
    where the energy test failed, ⌈ln(energy_tol / last) / ln(energy_ratio)⌉; each at least 1,
    and given only where its window's rate is steady (STEADY_DECLINE_SPREAD). None where one of
    them is needed and not available (that window not a steady fall to a value above its link's
    tolerance, ``energies``, or its rate not steady, or another link farther outside its own
    tolerance than the largest residual's link, ``steady_decline``'s ``energy_farthest``). An
    estimate of those two alone: the stop test also needs the continuity residual within its
    tolerance and each link's energy residual within its own, and a decline that slows needs more
    (measured below, ``steady_decline``)."""
    energies: tuple[float, ...] | None = None
    """m. Where the energy test failed at the last iterate and the largest energy residual fell
    steadily (the tests of STEADY_DECLINE_ITERATIONS and STEADY_DECLINE_FLOOR on it) to a last
    value still above its link's tolerance (``energy_tol``): that residual of the same iterates
    as ``changes``, each the residual of the iterate its change leads to, oldest first; None
    elsewhere (the energy test met, its residual not falling steadily, or the largest residual
    within its own link's tolerance while another link's is not)."""
    energy_ratio: float | None = None
    """The largest ratio of one of those residuals to the one before (below 1); None where
    ``energies`` is None."""
    energy_tol: float | None = None
    """m. The energy stop test's tolerance on the link of the largest energy residual at the
    last iterate (``energy_tolerances``); None where ``energies`` is None."""


def steady_decline(
    changes: Sequence[float],
    flow_scale: float,
    limit: int,
    stop: float,
    *,
    energies: Sequence[float],
    energy_met: bool,
    energy_tol: float,
    energy_farthest: bool = True,
) -> SteadyDecline | None:
    """Whether an inner solve stopped at its iteration ``limit`` was still converging steadily,
    from its largest flow change of each iteration (``changes``, oldest first; the last
    STEADY_DECLINE_ITERATIONS + 1 are used), the largest flow of its last iterate
    (``flow_scale``, m³/s), the largest flow change its stop test allows there (``stop``, m³/s),
    its largest energy residual of the same iterates (``energies``, m, one for each change),
    whether its energy test was met at its last iterate (``energy_met``: the stop test's own
    comparison on every link), the tolerance on the link of the largest energy residual
    there (``energy_tol``, m) and whether no link is farther outside its own tolerance than that
    link (``energy_farthest``, below): the three tests of STEADY_DECLINE_ITERATIONS,
    STEADY_DECLINE_REMAINING (with STEADY_DECLINE_SLOW) and STEADY_DECLINE_FLOOR on the flow
    changes, and a fourth
    (proposal loose-ends.md §3 CS-3): the last change above ``stop``, or the energy test failed
    and the energy residuals falling steadily (the tests of STEADY_DECLINE_ITERATIONS and
    STEADY_DECLINE_FLOOR on them) at a steady rate (STEADY_DECLINE_SPREAD) to a last value still
    above ``energy_tol``. Where the links' tolerances differ (heads above about 1e8 m,
    ENERGY_ROUNDOFF), the largest residual can lie within its own link's tolerance while a smaller
    one fails its own; that window then says nothing of the link that fails, and counts neither
    in the fourth test nor in the estimate (round 4's review of CS-3, G2: words that said the
    residual would reach a tolerance it was already below; over every limit in the samples
    below this changes 6, 4 and 4 (solve, limit) pairs at Tolerance 1e-9, 1e-5 and 1e-3, all of
    which converged 2 to 6 iterations later). Nor does that window count in the estimate where a
    smaller residual lies farther outside its own link's tolerance than the largest lies outside
    its link's (``energy_farthest`` False: |e_j| × tol_max > |e_max| × tol_j for some link j,
    cross-multiplied; where links tie for the largest residual, the first's tolerance is the one
    passed, and another of them with a smaller tolerance is farther outside it): the estimate
    would follow a link other than the one that needs the most iterations, and be short
    (proposal solver-limits.md §3 D3; closed form: two links between heads of 1e9 + 10 and 1e9 m
    and of 1.2 and 0 m, the first's residual the largest, the second's farther outside its
    tolerance, 215 further iterations from the first's window where the second needs 300). The
    links' tolerances differ by their heads (ENERGY_ROUNDOFF, heads above about 1e8 m) and by
    their losses |h(Q)| (``energy_tolerances``), which far from the root can be large: the
    assigned-flow fuzz seed 20454 at Maximum iterations 19 has its largest residual, 1.16e-3 m,
    against a tolerance of 3.25e-4 m, 3.57 times it, while another link's, 2.07e-4 m, is 2,070
    times its 1e-7 m, and the window's estimate of 1 was 6 short. The window still counts as the
    decline the words give (true of the largest residual), with no estimate: above its stop the rule
    holds on the flow change. Within its stop the energy residual alone carried the fourth test,
    and it no longer does: such a solve gets the older words, the price of never giving a
    number for the wrong link (as G2's). In the review's sweep of D2 (307 limit-stops) a link was
    farther outside its own tolerance at 87, all iterates diverging (flows of 1e15 to 1e75 m³/s)
    where the rule did not hold anyway. Once the change is within its stop tolerance its
    fall says nothing about the residuals, and only the energy residual's own fall can show that
    the solve is still converging: at a loose Tolerance the energy residual decides when a solve
    stops (the 0.3 m spool of CS-3 at Tolerance 1.45e-4 has its change within its stop from 101
    iterations on, its residual falling to 0.9516 or less of the one before in each, and
    converges at 261). Where the energy test was met, the solve failed on its continuity
    residual, of which neither fall says anything. Only the message of the failed solve uses it;
    the iteration and its values do not.

    The measurements below are of the rule of method 1.6.3 to 1.6.6, before STEADY_DECLINE_SLOW
    and ``energy_farthest`` (method 1.6.7, proposal solver-limits.md §3 D2 and D3, measured where
    those are). Measured on the corpus of TSD §10.4 and the three fuzz profiles' other seeds (9,190
    projects) at Maximum iterations 10, 25, 50 and 100: 5,435 inner solves stopped at their
    limit. Each was solved again from the same start with a limit of 1,000, and of 5,000 where it
    still had not converged and its last six changes fell: 4,840 converged (8 of them after more
    than 1,000 iterations), 595 did not (283 a singular matrix, 257 diverged, 55 still stopped at
    their limit, 53 of them at 1,000 with changes that no longer fell and 2 at 5,000, a stall
    and a wander at round-off). The rule holds for 231, all of which converged (228 within 1,000
    iterations; largest ratio 0.984, estimated remaining change at most 0.23 of the largest
    flow, floor at most 0.354 of the last change), and for none of the 595. The four tests leave
    out, in that order, 592, 3, none and none of the 595, and 4,576, 28, 4 and 1 of the 4,840
    (the first test leaves out every solve stopped at a limit of 10; the fourth, one whose
    change is within its stop tolerance and whose energy residual falls towards a floor, which
    converged 5 iterations later). The three of the 595 that fall ten times are the halving
    solves of STEADY_DECLINE_REMAINING, at four times its bound and more. At a limit of 1,000 the
    rule holds for both of the solves still not converged there that fall steadily: one (ratio
    0.986) converged in 1,095, the other (ratio 0.977, its change within its stop tolerance and
    its energy residual falling by 0.977) in 1,306. PRV V of loose-ends.md §3 CS-3 on a 0.3 m
    spool: ratio 0.951, estimated remaining change 0.0029 of the flow, floor 0.0054 of the last
    change; on a 1 m spool: 0.851, below 1e-7 and 2.6e-7.

    "None of the 595" holds at those four limits, not at every limit. In samples of 8,000 other
    fuzz projects at Tolerance 1e-9 (round 2's review of CS-3: fuzz seeds 0 to 2999, flow-control
    10000 to 10999 and assigned-flow 20000 to 20999 at Maximum iterations 11 to 14, 16 to 19, 22
    and 25; fuzz 6000 to 6999, flow-control 14000 to 14999 and assigned-flow 24000 to 24999 at
    15, 20, 30 and 50), the rule holds for 3,827 distinct inner solves, 8 of which do not
    converge: an inner solve of fuzz seed 898 at limits 11 to 14 and 16 to 18, whose flow change
    goes on to stall below its stop tolerance with its energy residual above its own, and one of
    flow-control seed 10809 at 13, which ends in a singular matrix. The fourth test leaves out 44
    there whose change is within its stop tolerance: 39 converged 1 to 6 iterations later, and 5
    never converge (fuzz seeds 898 at 19 and 22, STEADY_DECLINE_FLOOR and
    STEADY_DECLINE_ITERATIONS, and 2909 at 16 to 18, STEADY_DECLINE_SPREAD and
    STEADY_DECLINE_FLOOR). A fourth test of the change alone, above ``stop``, would leave out 79
    there and 12 on the corpus above (11 at the four limits and one at 1,000); the rule holds for
    35 and 11 of them, all converging, every one exactly at its estimate but two (1 and 2 further
    iterations where 2 and 4 were estimated).

    The estimate of further iterations (``SteadyDecline.further``) is given where each quantity
    it counts falls at a steady rate (STEADY_DECLINE_SPREAD). At the projects' Tolerance, 1e-9:
    on the corpus above, for 190 of the 233 solves (the 231, and the two at 1,000); against the
    iterations they needed it was at or above them in 175, below them in 15; where it is 10 or
    more (131 solves) they needed 20/34 (0.588) to 444/249 (1.78) times the estimate, where it is
    50 or more (51) 56/92 (0.609) to 1.78 times: the ratio of a slow decline still rises towards
    its limit. In the samples it is given for 929 of the 3,827 (one of which, flow-control seed
    10809's at 13, ends in a singular matrix); the 928 that converged needed 2/31 (0.0645) to 6/4
    (1.5) times it, and where it is 10 or more (547) 0.0645 to 26/18 (1.44) times. The 118
    overestimates by more than a factor of 2 are at limits 11 to 20, most in windows that fall
    by about half in each iteration, Newton's rate far from the root of a quadratic law, which
    ends in quadratic convergence sooner than that rate says; above 20 they needed 77/130
    (0.592) to 10/7 (1.43) times it. An estimate of the flow change alone would have been given
    for 216 and 1,263 there, up to 11 times short (an estimate of 1 where 11 were needed, the
    energy residual far outside its tolerance); the 406 of those the rule does not give are
    where the energy test failed and its residual does not fall at a steady rate (339 towards a
    floor, 47 at an unsteady rate, 17 not falling in each iteration) or falls to within its own
    link's tolerance (3). At looser Tolerances the energy residual decides when a solve stops: on
    1,200 of the 3,000 seeds (fuzz 6000 to 6399, flow-control 14000 to 14399, assigned-flow 24000
    to 24399) at Tolerance 1e-5, 1e-4 and 1e-3 (limits 15, 30, 50 and 100) the rule holds for 43,
    37 and 34 inner solves, all converging, and the estimate is given for 27, 28 and 28, which
    needed 3/14 (0.214) to 26/13 (2) times it, where the flow change's alone was up to 9.5, 28
    and 13 times short. The 0.3 m spool of CS-3 at Tolerance 1.45e-4, 3e-5, 1e-5, 1e-6 and 1e-3
    needs 161 further iterations at 100, as the estimate says, and at every limit up to 260
    exactly its estimate; at 1e-9, 240.

    Over every limit up to 1,000 (round 4's review of CS-3, G1, G3 and E1: the 8,000 seeds above at
    Tolerance 1e-9, 1e-5 and 1e-3, each inner solve met at Maximum iterations 11, 20 and 40, or 11
    and 25, solved again from its start and tested at each limit), the rule holds at 15,308, 11,716
    and 10,513 (solve, limit) pairs of 1,871, 1,087 and 739 inner solves. Of those pairs 40, 29 and
    12, in 10, 8 and 6 inner solves, never converge, 5 at each Tolerance with an estimate: fuzz seed
    1472 at 671, 808 and 996 (38, 42 and 37 at 1e-9, 29, 31 and 28 at 1e-5 and 1e-3, within its stop
    at 1e-3; an inner solve whose largest flow is 1.2e40 m³/s at iteration 996, 3.3e66 m³/s at 1,000
    and 3.4e69 m³/s at most, at 921; round 6's review of CS-3, N5), flow-control seed 10809 at 13
    (28, 23 and 23) and fuzz seed 2909 at 15, within its stop at each Tolerance (5;
    STEADY_DECLINE_SPREAD). The others are, at 1e-9 (those at 1e-5 and 1e-3 among them), fuzz seeds
    898 at 11 to 18, 1472 at 335, 809, 810, 911 to 915 and 997 to 999, 513 at 325, 903, 926 and 944,
    188 at 319 and 2232 at 177, flow-control seed 10830 at 286, and assigned-flow seeds 20431 at 53,
    223 and 224 and 24296 at 438 to 441, 472 and 473. No project ends not converged with the words
    of one of these pairs (checked through the API): fuzz seed 898 at 11 to 14 (11 to 13 at 1e-5, 11
    and 12 at 1e-3) ends with the words of a later inner solve, which converges from the same start
    at 15 (14 at 1e-5 and 1e-3), as the project does from 15 (14) on, and assigned-flow seed 20431's
    ends over-controlled, without them (round 5's review of CS-3, B2). The pairs that converged
    needed 1/24 (0.0417, assigned-flow seed 24093 at 11) to 393/190 (2.07, fuzz seed 2903 at 151),
    1/13 (0.0769) to 2.98 and 2/18 (0.111) to 2.38 times the estimate at 1e-9, 1e-5 and 1e-3 where
    the change is above its stop, and 1/2 (0.5) to 350/349 (1.003), 0.5 to 6/1 and 1/11 (0.0909) to
    6 where it is within it (where the estimate is 10 or more, 0.545 and 0.0909 to 466/153, 3.05,
    fuzz seed 1043 at 338, at 1e-5 and 1e-3). The 6 is assigned-flow seed 20454 at 19, at 1e-4 too
    (the 5,000 seeds 0 to 2999, 10000 to 10999 and 20000 to 20999 at limits 11, 13, 16, 19 and 25):
    its largest residual, 1.16e-3 m, falls to 0.0785 or less of the one before against its link's
    tolerance of 3.25e-4 m, an estimate of 1, while two other links fail their own tolerances, which
    the estimate did not follow (since 1.6.7 there is none: ``energy_farthest``). A finite window
    cannot tell a slow geometric decline apart from a slow approach to a cycle much smaller than
    the flows (ratios near 1 throughout); none was found, and the message says only that more
    iterations may let the solve converge."""
    window = _falling(changes)
    if window is None:
        return None  # a change of exactly 0 that did not converge is a stall
    ratios = [b / a for a, b in itertools.pairwise(window)]
    ratio = max(ratios)
    last = window[-1]
    # Far from where it converges, only a slow, steady decline (STEADY_DECLINE_SLOW).
    slow = min(ratios) >= STEADY_DECLINE_SLOW and min(ratios) >= ratio**STEADY_DECLINE_SPREAD
    if not (last * ratio / (1.0 - ratio) <= STEADY_DECLINE_REMAINING * flow_scale or slow):
        return None
    if not _towards_zero(window):
        return None
    falling = None if energy_met else _falling(energies)
    if falling is not None and not (_towards_zero(falling) and falling[-1] > energy_tol):
        # Towards a floor, a residual that stalls above its tolerance; or the largest residual
        # already within its own link's tolerance while another link's is not, of which its
        # window says nothing (an estimate of it would be 1 below its own tolerance).
        falling = None
    energy_ratios = [b / a for a, b in itertools.pairwise(falling or ())]
    # No estimate from the largest residual's window where another link is farther outside its
    # own tolerance (``energy_farthest``; proposal solver-limits.md §3 D3).
    energy_further = (
        _further(falling[-1], energy_tol, energy_ratios) if falling and energy_farthest else None
    )
    if not (last > stop or energy_further is not None):
        return None  # within its stop, and the residual not falling at a steady rate
    estimates = [_further(last, stop, ratios)] if last > stop else []
    if not energy_met:  # the energy residual's estimate is needed too
        estimates.append(energy_further)
    known = [e for e in estimates if e is not None]
    return SteadyDecline(
        limit=limit,
        changes=tuple(window),
        ratio=ratio,
        stop=stop,
        further=max(known) if len(known) == len(estimates) else None,
        energies=tuple(falling) if falling else None,
        energy_ratio=max(energy_ratios) if falling else None,
        energy_tol=energy_tol if falling else None,
    )


def _falling(values: Sequence[float]) -> list[float] | None:
    """The last STEADY_DECLINE_ITERATIONS + 1 of ``values`` where they are that many, every one
    finite and above 0, and each below the one before (``steady_decline``); None elsewhere."""
    window = [float(v) for v in values][-(STEADY_DECLINE_ITERATIONS + 1) :]
    if len(window) < STEADY_DECLINE_ITERATIONS + 1 or not all(
        math.isfinite(v) and v > 0.0 for v in window
    ):
        return None
    if not max(b / a for a, b in itertools.pairwise(window)) < 1.0:
        return None  # not a fall in each iteration
    return window


def _towards_zero(window: Sequence[float]) -> bool:
    """Whether a falling window points to zero rather than to a floor (STEADY_DECLINE_FLOOR)."""
    first, middle, last = window[0], window[STEADY_DECLINE_ITERATIONS // 2], window[-1]
    curvature = first - 2.0 * middle + last
    if not curvature > 0.0:
        return True  # the middle value at or above the mean of the other two: no floor
    return (first * last - middle * middle) / curvature <= STEADY_DECLINE_FLOOR * last


def _further(last: float, target: float, ratios: Sequence[float]) -> int | None:
    """The iterations a value falling from ``last`` at the largest of ``ratios`` per iteration
    would need to reach ``target``, ⌈ln(target / last) / ln r⌉ and at least 1, where the rate is
    steady (STEADY_DECLINE_SPREAD); None elsewhere (``SteadyDecline.further``)."""
    ratio = max(ratios)
    if not min(ratios) >= ratio**STEADY_DECLINE_SPREAD:
        return None
    return max(1, math.ceil((math.log(target) - math.log(last)) / math.log(ratio)))


DIVERGED = "the iteration diverged (non-finite head loss)"
"""The start of the message of an inner solve stopped because a value of its iterate was not a
finite number; ``diverged_message`` adds the laws that gave one. Where none did, an energy
balance was not a finite number, and the message is ``balance_message``'s instead (method
1.6.2), so this never stands alone."""


@dataclass(frozen=True)
class NonFiniteLaw:
    """A link whose own law gave a value that is not a finite number at the iterate where the
    iteration diverged (``diverged_message``; CLAUDE.md D7: the NOT_CONVERGED flag names where
    the solve failed). A Newton link's law: its head loss h, its slope dh/dQ, or both, or its
    computation raised (``evaluate_each``); a head offset (a branch leg): its offset; an active
    PRV's or PSV's held head (its setpoint head with the port's velocity head,
    ``LinkState.head``)."""

    link: int
    """The link's index in the network."""
    element_id: str
    """The connection or component the link belongs to (the id results, traces and flags use)."""
    flow: float
    """m³/s: the link's flow in that iterate; for a head offset or a held head, the flow of the
    link its value depends on (``HeadOffsetLaw.reference``, ``LinkState.reference_link``)."""
    value: str
    """What was not a finite number: 'head loss', 'slope dh/dQ', 'head loss and slope dh/dQ',
    'head offset' or 'held head'; for a law that raised (``evaluate_each``), 'head loss and
    slope dh/dQ, whose computation raised <exception name>,'."""
    coefficient: float | None = None
    """s²/m⁵: the law's loss coefficient c at that flow (h = c Q|Q|; ``law_coefficient``), where
    its law has one and it is a finite number; None otherwise."""
    coefficient_name: str = ""
    """What ``coefficient`` is, in words ('loss coefficient K/(2 g A²)', ...)."""


def law_coefficient(law: LinkLaw, flow: float) -> tuple[str, float] | None:
    """The loss coefficient c of a law at ``flow``, h = c Q|Q| (+ a constant), and its name, for
    a divergence message: a valve's K/(2 g A²), an equipment item's c, an orifice plate's
    K/(2 g A²) at that flow, and a pipe connection's fittings' Σ n K/(2 g A²) for the flow's
    direction where the fittings' term of its law is not a finite number there (a pipe's
    friction has no single coefficient). None for other laws, or where it is not a finite
    number."""
    found: tuple[str, float] | None = None
    if isinstance(law, ValveLaw):
        found = ("loss coefficient K/(2 g A²)", law.coefficient)
    elif isinstance(law, QuadraticLossLaw):
        found = ("loss coefficient c", law.coefficient)
    elif isinstance(law, OrificeLaw):
        try:
            found = ("loss coefficient K/(2 g A²)", law.loss_coefficient(flow))
        except (ArithmeticError, ValueError):  # fluids' C at a runaway flow
            found = None
    elif isinstance(law, PipeConnectionLaw):
        minor = law.minor_coefficient(flow)
        q_abs = abs(flow)
        terms = (minor * flow * q_abs, 2.0 * minor * q_abs)  # its fitting term, as evaluate's
        if minor > 0.0 and not all(math.isfinite(t) for t in terms):
            found = ("fittings' loss coefficient Σ n K/(2 g A²)", minor)
    if found is None or not math.isfinite(found[1]):
        return None
    return found


def _element_id(link: SolverLink) -> str:
    return link.connection_id or link.component_id or link.key


def nonfinite_law(link: SolverLink, law: LinkLaw | None, flow: float, value: str) -> NonFiniteLaw:
    """A ``NonFiniteLaw`` for ``link``, with its law's coefficient where it has one."""
    named = law_coefficient(law, flow) if law is not None else None
    return NonFiniteLaw(
        link=link.index,
        element_id=_element_id(link),
        flow=flow,
        value=value,
        coefficient=named[1] if named else None,
        coefficient_name=named[0] if named else "",
    )


def diverged_message(found: Sequence[NonFiniteLaw]) -> str:
    """``DIVERGED``, then each law that gave a value that is not a finite number, with the flow
    and its coefficient: "...: not a finite number in the law of 'V1' (slope dh/dQ at a flow
    of 0.00239 m³/s; loss coefficient K/(2 g A²) = 1.69351e+308 s²/m⁵)". Ids are quoted, as
    every element a message names (the web app gives each its name and links it). With none
    found, ``DIVERGED`` alone (the solve then names the energy balances, ``balance_message``)."""
    if not found:
        return DIVERGED
    terms = []
    for item in found:
        coefficient = (
            f"; {item.coefficient_name} = {item.coefficient:.6g} s²/m⁵"
            if item.coefficient is not None
            else ""
        )
        terms.append(
            f"'{item.element_id}' ({item.value} at a flow of {item.flow:.3g} m³/s{coefficient})"
        )
    laws = "law" if len(terms) == 1 else "laws"
    return f"{DIVERGED}: not a finite number in the {laws} of {_listed(terms)}"


def _listed(terms: Sequence[str]) -> str:
    return terms[0] if len(terms) == 1 else ", ".join(terms[:-1]) + " and " + terms[-1]


DIVERGED_BALANCE = "the iteration diverged (non-finite energy balance)"
"""The start of the message of an inner solve stopped because an energy balance of its iterate
was not a finite number where every law, head offset and held head was one (method 1.6.2);
``balance_message`` adds the links whose balance it was."""


@dataclass(frozen=True)
class NonFiniteBalance:
    """A link whose energy balance h − (H_start − H_end) is not a finite number at the iterate
    where the iteration diverged, though its law is (TSD §12 item 19, method 1.6.2): a head near
    the largest double against a large loss (a reservoir at -1e5 Pa(g) in a density near the
    smallest the schema allows: -DBL_MAX + h), or two heads of opposite sign whose difference
    overflows. Never a ``NonFiniteLaw``: its law gave finite numbers."""

    link: int
    element_id: str
    flow: float
    """m³/s: the link's flow in that iterate."""
    loss: float
    """m: h, the link's head loss (or head offset) in that iterate."""
    start_head: float
    """m: H_start, the EGL at the link's start node."""
    end_head: float
    """m: H_end, the EGL at its end node."""
    start_holder: str | None = None
    """The component that fixes H_start (a reservoir, a reference node, an active PRV or PSV),
    where the balance would be finite without that head; None otherwise."""
    end_holder: str | None = None
    """The same for H_end."""


def _holder_needed(loss: float, start_head: float, end_head: float) -> tuple[bool, bool]:
    """Which ends the overflow of h − (H_start − H_end) comes from: each end without whose head
    the balance would be a finite number; both where neither alone is enough."""
    start = math.isfinite(loss - (0.0 - end_head))
    end = math.isfinite(loss - (start_head - 0.0))
    return (start, end) if start or end else (True, True)


def balance_message(found: Sequence[NonFiniteBalance]) -> str:
    """``DIVERGED_BALANCE``, then each link whose energy balance is not a finite number, with the
    EGLs at its ends, the component that fixes the head it overflows from, its loss and its flow:
    "...: not a finite number in the energy balance h − (H_start − H_end) of 'L1' (an EGL of
    -1.79769e+308 m at its start, fixed by 'R1', and of 0 m at its end, with a head loss of
    1.7534e+304 m at a flow of 0.00239 m³/s)". Ids are quoted, so the web app names and links
    them. With none found, ``DIVERGED`` alone."""
    if not found:
        return DIVERGED
    terms = []
    for item in found:
        at_start = f", fixed by '{item.start_holder}'" if item.start_holder else ""
        at_end = f", fixed by '{item.end_holder}'" if item.end_holder else ""
        terms.append(
            f"'{item.element_id}' (an EGL of {item.start_head:.6g} m at its start{at_start}, and "
            f"of {item.end_head:.6g} m at its end{at_end}, with a head loss of {item.loss:.6g} m "
            f"at a flow of {item.flow:.3g} m³/s)"
        )
    what = "balance" if len(terms) == 1 else "balances"
    return (
        f"{DIVERGED_BALANCE}: not a finite number in the energy {what} h − (H_start − H_end) of "
        f"{_listed(terms)}"
    )


SINGULAR = "the linear system could not be solved (singular matrix)"
"""The start of the message of an inner solve stopped because SuperLU found its Newton step's
Schur matrix singular; ``singular_message`` adds the links whose weight was lost in rounding."""


@dataclass(frozen=True)
class LostWeight:
    """A Newton link whose weight 1/(dh/dQ) in the Schur matrix A21 D⁻¹ A12 is lost in rounding
    where it is added to the weights of the other links at its end in a part of the free nodes,
    and that leads from that part towards the fixed heads, alone or with others lost likewise
    (``lost_weights``): that part's rows are then an ungrounded Laplacian in floating point, and
    SuperLU finds the step singular, though the steady state is determined (TSD §12 item 19,
    method 1.6.2)."""

    link: int
    element_id: str
    flow: float
    """m³/s: the link's flow in the iterate whose step was singular."""
    slope: float
    """s/m²: the slope dh/dQ the Jacobian used (``jacobian_slopes``)."""
    coefficient: float | None = None
    """s²/m⁵: its law's loss coefficient at that flow (``law_coefficient``); None if none."""
    coefficient_name: str = ""


def lost_weights(d_inv: FloatArray, sc: IntArray, ec: IntArray, nf: int) -> list[int]:
    """The Newton positions whose weight is lost from the Schur matrix's diagonal at an end in a
    part of the free nodes that no kept weight grounds, and that lead from that part towards the
    fixed heads: each a way from that part to them that its rows lack, the cause of a singular
    step. ``sc``, ``ec``: each link's head-unknown column at its start and end (−1 at a head the
    step holds fixed: a reservoir's or reference node's, an active PRV's or PSV's held node, a
    floating section's held node); ``nf``: the number of columns.

    At each column the weight w of a link is lost where fl(S + w) = S, S the sum of the weights
    of the other links there, rounded once (``math.fsum``): exact for that sum, which is the
    matrix's own entry where two links meet (a bridge's far end), across a binade too, where a
    half-ulp test on the assembled entry is not. A column is grounded where a link reaches it
    from a fixed head or a grounded column with its weight kept at that column. The columns
    not grounded fall into parts, two columns joined by a weight kept at both its ends being in
    one part. Each end of a link is examined on its own: a link is named from an end where its
    weight is lost, in a part, if its other end is a fixed head, a grounded column, or a column
    of another part that reaches a fixed head or a grounded column through links (kept or lost)
    that do not pass through the part at this end. Of two valves in series, each lost at both
    its ends, both are named: the part between them reaches the fixed heads through the first,
    and the part beyond the second through it and then the first. A link whose two ends lie in
    one part joins it to itself and is named from neither. From an end in a part, a link into a
    part that reaches the fixed heads only back through the first (a dead end beyond it) leads
    nowhere and is not named from that end; where its weight is lost at the dead end's own end,
    it is named from there, the dead end's one way to the fixed heads (a valve lost at both its
    ends before a plug; review of open defects round two, AS-3). A link whose two ends share a
    column adds nothing to the matrix. The coupling of an active PRV or PSV, which makes the
    matrix non-symmetric, is not examined: a singularity it causes, or one from a weight lost
    only in a partial sum, is not found, and [] is returned."""
    joins = np.flatnonzero(sc != ec).tolist()
    at_column: list[list[int]] = [[] for _ in range(nf)]
    for pos in joins:
        for j in (int(sc[pos]), int(ec[pos])):
            if j >= 0:
                at_column[j].append(pos)
    lost: set[tuple[int, int]] = set()
    for j, positions in enumerate(at_column):
        if len(positions) < 2:
            continue  # a weight alone is the whole entry
        weights = [float(d_inv[p]) for p in positions]
        for i, pos in enumerate(positions):
            others = math.fsum(weights[:i] + weights[i + 1 :])
            if others + weights[i] == others:
                lost.add((pos, j))
    grounded = np.zeros(nf, dtype=bool)
    reached_from: list[list[int]] = [[] for _ in range(nf)]
    queue: deque[int] = deque()
    for pos in joins:
        a, b = int(sc[pos]), int(ec[pos])
        for here, there in ((a, b), (b, a)):
            if here < 0 or (pos, here) in lost:
                continue
            if there >= 0:
                reached_from[there].append(here)
            elif not grounded[here]:
                grounded[here] = True
                queue.append(here)
    while queue:
        for v in reached_from[queue.popleft()]:
            if not grounded[v]:
                grounded[v] = True
                queue.append(v)

    # The parts: columns joined by weights kept at both ends (union-find). A kept weight carries
    # grounding both ways, so a part's columns are all grounded or none.
    parent = list(range(nf))

    def find(v: int) -> int:
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for pos in joins:
        a, b = int(sc[pos]), int(ec[pos])
        if a >= 0 and b >= 0 and (pos, a) not in lost and (pos, b) not in lost:
            parent[find(a)] = find(b)
    ground = -1  # the fixed heads and the grounded columns, as one

    def part(j: int) -> int:
        return ground if j < 0 or grounded[j] else find(j)

    between: defaultdict[int, set[int]] = defaultdict(set)
    for pos in joins:
        p, r = part(int(sc[pos])), part(int(ec[pos]))
        if p != r:
            between[p].add(r)
            between[r].add(p)
    reaches: dict[tuple[int, int], bool] = {}

    def reaches_ground(start: int, avoiding: int) -> bool:
        """Whether ``start`` reaches the fixed heads through links, never entering ``avoiding``."""
        if (start, avoiding) not in reaches:
            seen, frontier, found_way = {start, avoiding}, deque([start]), False
            while frontier and not found_way:
                for r in between[frontier.popleft()]:
                    found_way = found_way or r == ground
                    if r not in seen:
                        seen.add(r)
                        frontier.append(r)
            reaches[(start, avoiding)] = found_way
        return reaches[(start, avoiding)]

    found: list[int] = []
    for pos in joins:
        a, b = int(sc[pos]), int(ec[pos])
        for here, there in ((a, b), (b, a)):
            if here < 0 or grounded[here] or (pos, here) not in lost:
                continue
            p, r = find(here), part(there)
            if r == ground or (r != p and reaches_ground(r, p)):
                found.append(pos)
                break
    return found


@dataclass(frozen=True)
class SmallestShare:
    """Of the weights 1/(dh/dQ) added into the Schur matrix's diagonal at each head column with
    two or more, the one that is the smallest share of that sum: w / ulp(S), S the sum of the
    other weights there, rounded once (``smallest_share``). Named where the step is singular and
    no lost weight is (proposal solver-limits.md §5 SB-2): a fact true without a threshold. In
    every case the design measured it named a nearly closed valve (one of two in parallel into
    one dead part, or one kept in its sum by less than about an ulp, which the LU's elimination
    then loses) or, in a runaway iterate, a pipe at a flow the largest flow shows absurd."""

    link: int
    element_id: str
    share: float
    """Units in the last place of the sum of the other weights at its end."""
    slope: float
    """s/m²: the slope dh/dQ the Jacobian used."""
    flow: float
    """m³/s: the link's flow in the iterate whose step was singular."""


@dataclass(frozen=True)
class LargestFlow:
    """The largest flow in magnitude of the iterate whose step was singular, and its link
    (proposal solver-limits.md §5 SB-2): in a runaway iterate (flows of 1e7 to 1e29 m³/s in the
    fuzz census, the matrix singular as a whole) it shows that no single link is the cause."""

    link: int
    element_id: str
    flow: float
    """m³/s, signed as the link's flow."""


def smallest_share(
    d_inv: FloatArray, sc: IntArray, ec: IntArray, nf: int
) -> tuple[int, float] | None:
    """The Newton position whose weight is the smallest share of a sum in the Schur matrix's
    diagonal, and that share (``SmallestShare``): at each column with two or more weights, each
    weight w over ulp(S), S the others' sum rounded once (``math.fsum``, as ``lost_weights``
    sums them), the smallest over every column and link, the first in column order on a tie.
    None where no column has two weights (a weight alone is the whole entry)."""
    at_column: list[list[int]] = [[] for _ in range(nf)]
    for pos in np.flatnonzero(sc != ec).tolist():
        for j in (int(sc[pos]), int(ec[pos])):
            if j >= 0:
                at_column[j].append(pos)
    best: tuple[int, float] | None = None
    for positions in at_column:
        if len(positions) < 2:
            continue
        weights = [float(d_inv[p]) for p in positions]
        for i, pos in enumerate(positions):
            share = weights[i] / math.ulp(math.fsum(weights[:i] + weights[i + 1 :]))
            if best is None or share < best[1]:
                best = (pos, share)
    return best


def singular_message(
    found: Sequence[LostWeight],
    iteration: int,
    *,
    resumed: bool = False,
    smallest: SmallestShare | None = None,
    largest: LargestFlow | None = None,
) -> str:
    """``SINGULAR``, then which iterate the step was taken from (``iteration``: the steps taken
    before it; 0 at the inner solve's starting flows, which are the previous solve's where
    ``resumed``: the flows handed in, after a status change in the outer loop, or a warm start)
    and each link whose weight was lost, with its slope, flow and coefficient: "...: in Newton
    iteration 1, at the starting flows, the weight 1/(dh/dQ) of 'V1' (a slope of 8.46e+17 s/m²
    at a flow of 0.00239 m³/s; loss coefficient K/(2 g A²) = 1.76758e+20 s²/m⁵) is lost in
    rounding: added to the weights of the other links at its end beyond it, it leaves their sum
    unchanged, so the network beyond it, which reaches a fixed or held head only through it, has
    none in the Newton step".

    With none found, the facts that hold without a threshold, where given (proposal
    solver-limits.md §5 SB-2; method 1.6.7): "...: in Newton iteration 4, at the flows after
    iteration 3, no weight 1/(dh/dQ) lost in rounding was found to leave a part of the network
    with no fixed or held head; the smallest share of a sum is the weight of 'VB', 0.248 units
    in the last place of the sum of the other weights at its end (a slope of 9.08e+15 s/m² at a
    flow of -0.000589 m³/s); the largest flow of that iterate is 0.00104 m³/s, in 'L2'", each
    fact left out where it is missing or not finite; with neither, ``SINGULAR`` alone."""
    start = "the previous solve's flows" if resumed else "the starting flows"
    where = start if iteration == 0 else f"the flows after iteration {iteration}"
    # Newton's count restarts with each inner solve: past its first step, say which solve it is.
    of = f" of a solve started from {start}" if resumed and iteration > 0 else ""
    if not found:
        facts = []
        if smallest is not None and all(
            math.isfinite(x) for x in (smallest.share, smallest.slope, smallest.flow)
        ):
            facts.append(
                f"the smallest share of a sum is the weight of '{smallest.element_id}', "
                f"{smallest.share:.3g} units in the last place of the sum of the other weights at "
                f"its end (a slope of {smallest.slope:.3g} s/m² at a flow of "
                f"{smallest.flow:.3g} m³/s)"
            )
        if largest is not None and math.isfinite(largest.flow):
            facts.append(
                f"the largest flow of that iterate is {abs(largest.flow):.3g} m³/s, in "
                f"'{largest.element_id}'"
            )
        if not facts:
            return SINGULAR
        return (
            f"{SINGULAR}: in Newton iteration {iteration + 1}{of}, at {where}, no weight "
            "1/(dh/dQ) lost in rounding was found to leave a part of the network with no fixed "
            f"or held head; {'; '.join(facts)}"
        )
    terms = []
    for item in found:
        coefficient = (
            f"; {item.coefficient_name} = {item.coefficient:.6g} s²/m⁵"
            if item.coefficient is not None
            else ""
        )
        terms.append(
            f"'{item.element_id}' (a slope of {item.slope:.3g} s/m² at a flow of "
            f"{item.flow:.3g} m³/s{coefficient})"
        )
    # "A fixed or held head": every head the step holds fixed (``lost_weights``), a reservoir's
    # or reference node's, an active PRV's or PSV's held head, or a floating section's held
    # level, where no reservoir or reference node is reached.
    if len(terms) == 1:
        lost = (
            "is lost in rounding: added to the weights of the other links at its end beyond it, "
            "it leaves their sum unchanged, so the network beyond it, which reaches a fixed or "
            "held head only through it"
        )
        weights = "weight"
    else:
        lost = (
            "are lost in rounding: added to the weights of the other links at their ends beyond "
            "them, each leaves that sum unchanged, so the network beyond them, which reaches a "
            "fixed or held head only through them"
        )
        weights = "weights"
    return (
        f"{SINGULAR}: in Newton iteration {iteration + 1}{of}, at {where}, the {weights} "
        f"1/(dh/dQ) of "
        f"{_listed(terms)} {lost}, has none in the Newton step"
    )


@dataclass
class BridgeSteps:
    """How the inner solves of one run of the outer loop meet a singular Newton step, and what
    they met (proposal solver-limits.md §5 SB-1; method 1.6.7). One record is shared by every
    inner solve of the run (``status.run_outer_loop``); a search's solves at fixed flows and a held
    pump's closed trial keep one of their own, taking bridge steps as the run does, whose counts
    (``available``, ``taken``) are added to the run's and whose ``unresolved`` is dropped
    (``status._first_running_point``, the merge review of slices A and C, finding 2;
    ``status._closed_state_holds``, method 1.6.8)."""

    take: bool
    """Take the bridge step (``bridge_step``) where SuperLU finds the step singular and one is
    available; False to stop there as before, only counting it in ``available``."""
    available: int = 0
    """Singular steps met, and not taken, on which a bridge step was available."""
    taken: int = 0
    """Bridge steps taken."""
    unresolved: list["UnresolvedRule"] = field(default_factory=list)
    """In a run that takes bridge steps, the status rules whose result would change with the
    heads they read moved within the round-off of the EGLs at their elements' ends
    (``status._update_controls``; the slice's review, F1 and F2), each the first such decision of
    its element: the rule that decides the element's status, for a closed pump at the closed tie
    its rule with the tie decided (``status._closed_tie_rule``; the merge review of slices A and
    C, finding 1)."""
    at_tie: set[str] = field(default_factory=set)
    """Of ``unresolved``, the elements whose record was made as a closed tie's: a closed
    fixed-speed pump on a curve rising at zero flow whose own rule was decided within the round-off
    and whose rule with the tie decided was not (``status._note_unresolved``). Its run withdraws
    such a record where it ends converged with the pump running from the crossing its search
    found, and keeps it otherwise (``status._settle_ties``; the review of the merge review's
    fixes, F1 and F2)."""


@dataclass(frozen=True)
class UnresolvedRule:
    """A status rule decided within the round-off of the EGLs at its element's ends, in a run
    taking bridge steps (``BridgeSteps.unresolved``): with each head it reads moved by up to
    ``roundoff``, its result changes, so the heads cannot tell what it decided."""

    element_id: str
    kind: str
    """The element's kind in words ('check valve', 'PRV', 'pump', …)."""
    roundoff: float
    """m: ENERGY_ROUNDOFF × the larger magnitude of the EGLs at the element's ends, the energy
    stop test's round-off term there (``energy_tolerances``)."""


def dangling_bridges(sc: IntArray, ec: IntArray, nf: int) -> list[int]:
    """The Newton positions that are bridges of the graph of the head columns and the ground,
    every fixed or held head (column −1) one vertex: links whose removal leaves a part of the
    free nodes with no fixed or held head, which reaches one only through them (Tarjan's
    algorithm, iterative, from the ground: R. E. Tarjan, "A note on finding the bridges of a
    graph", Information Processing Letters 2(6), 1974, 160-161). Every column reaches the ground
    through Newton links (head-offset links merge their nodes into one column), so every bridge
    found has the ground on one side and dangles on the other. Two links between the same columns
    are no bridge (each is the other's way round); a link joining a column to itself, or two
    fixed heads, joins nothing. ``sc``, ``ec``, ``nf`` as for ``lost_weights``."""
    ground = nf
    adjacent: list[list[tuple[int, int]]] = [[] for _ in range(nf + 1)]
    for pos in range(sc.size):
        a = ground if sc[pos] < 0 else int(sc[pos])
        b = ground if ec[pos] < 0 else int(ec[pos])
        if a != b:
            adjacent[a].append((b, pos))
            adjacent[b].append((a, pos))
    order = [-1] * (nf + 1)
    """Each vertex's discovery index (−1: not reached yet)."""
    low = [0] * (nf + 1)
    """The least discovery index reached from the vertex's subtree by one link not to its
    parent's."""
    order[ground] = low[ground] = 0
    count = 1
    found: list[int] = []
    stack: list[tuple[int, int, int]] = [(ground, -1, 0)]
    """(vertex, the link it was reached by, the next of its links to look at)."""
    while stack:
        u, via, i = stack[-1]
        if i < len(adjacent[u]):
            stack[-1] = (u, via, i + 1)
            v, pos = adjacent[u][i]
            if pos == via:
                continue
            if order[v] < 0:
                order[v] = low[v] = count
                count += 1
                stack.append((v, pos, 0))
            else:
                low[u] = min(low[u], order[v])
            continue
        stack.pop()
        if stack:
            parent = stack[-1][0]
            low[parent] = min(low[parent], low[u])
            if low[u] > order[parent]:
                found.append(via)
    return sorted(found)


def _cut_parts(sc: IntArray, ec: IntArray, nf: int, is_cut: NDArray[np.bool_]) -> IntArray:
    """Each column's part with the cut links taken out (``bridge_step``): columns joined by kept
    links are one part (union-find), and the columns a kept link joins to a fixed or held head
    are the ground's part, −1; any other part is numbered by one of its columns."""
    parent = list(range(nf))

    def find(v: int) -> int:
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    grounded: set[int] = set()
    for pos in np.flatnonzero(~is_cut).tolist():
        a, b = int(sc[pos]), int(ec[pos])
        if a >= 0 and b >= 0:
            parent[find(a)] = find(b)
        elif a >= 0 or b >= 0:
            grounded.add(max(a, b))
    ground = {find(j) for j in grounded}
    return np.array([-1 if find(j) in ground else find(j) for j in range(nf)], dtype=np.int64)


def _part_columns(member: IntArray) -> dict[int, IntArray]:
    """Each part's columns in increasing order (``bridge_step``), the ground's part −1 included:
    what ``np.flatnonzero(member == part)`` gives, found for every part at once."""
    order = np.argsort(member, kind="stable")
    keys, starts = np.unique(member[order], return_index=True)
    bounds = zip(starts.tolist(), [*starts[1:].tolist(), member.size], strict=True)
    return {int(k): order[s:e] for k, (s, e) in zip(keys.tolist(), bounds, strict=True)}


def _part_sums(
    m21: sp.csr_matrix, columns: dict[int, IntArray], parts: Sequence[int]
) -> dict[int, dict[int, float]]:
    """Each part's rows of ``m21`` summed, its nonzero entries by Newton position in increasing
    order (``bridge_step``): one product of an indicator matrix with ``m21``, each sum taken over
    the part's rows in increasing order from 0, as ``m21[rows].sum(axis=0)`` takes it, so the
    sums are the same to the bit."""
    if not parts:
        return {}
    rows = np.concatenate([columns[part] for part in parts])
    which = np.repeat(np.arange(len(parts)), [columns[part].size for part in parts])
    indicator = sp.csr_matrix((np.ones(rows.size), (which, rows)), shape=(len(parts), m21.shape[0]))
    totals = sp.csr_matrix(indicator @ m21)
    totals.sort_indices()
    sums: dict[int, dict[int, float]] = {}
    for i, part in enumerate(parts):
        lo, hi = int(totals.indptr[i]), int(totals.indptr[i + 1])
        entries = zip(totals.indices[lo:hi].tolist(), totals.data[lo:hi].tolist(), strict=True)
        sums[part] = {int(p): float(x) for p, x in entries if x != 0.0}
    return sums


def bridge_step(
    d_inv: FloatArray,
    sc: IntArray,
    ec: IntArray,
    nf: int,
    m21: sp.csr_matrix,
    a12: sp.csr_matrix,
    continuity: FloatArray,
    energy: FloatArray,
    laws: Sequence[LinkLaw],
    q: FloatArray,
    h: FloatArray,
) -> tuple[FloatArray, FloatArray] | None:
    """(dH, dQ): the Newton step solved block by block with every dangling bridge cut
    (``dangling_bridges``), for a step whose Schur matrix SuperLU found singular (proposal
    solver-limits.md §5 SB-1; method 1.6.7). A nearly closed valve's weight 1/(dh/dQ), added at
    the far end beside weights 10¹⁶ or more times larger, is lost from the sum, or kept by less
    than an ulp and lost in the elimination; the part beyond it then has no fixed or held head in
    the step, though the steady state is determined. Cut, nothing small is added to anything:

    - each part beyond a bridge takes the bridge's flow change from its own continuity, the rows
      of the step's equations for its columns summed (exact: the links inside it cancel, and
      every other bridge its sums carry is known first: those of the parts hanging from it, and
      the pipe on an active PRV's or PSV's held port that the valve's coupling, ``m21``, puts in
      its other port's row, another part's bridge; the slice's review, C2-1);
    - the part with the fixed heads is solved as usual, with the bridges' flows known;
    - each part beyond, from the ground outward, takes the head at the bridge's far end from the
      bridge's own law at its new flow, h(Q + dQ) = (H_start + dH_start) − (H_end + dH_end),
      solved exactly in place of Newton's linear change slope × dQ (the design measured the
      linear change leaving the far heads off by about c dQ², 1e9 to 1e11 m, and the next step
      running away), and the rest of its columns from its own kept links, a Laplacian grounded
      at that head;
    - each kept link's flow change is Newton's, −(e + A12 dH)/(dh/dQ).

    A part whose summed continuity carries a kept link, or a coefficient other than ±1 (where an
    active PRV's or PSV's coupling adds to a link's own entry), is not its own: it stays joined
    to its parent, and the parts are found again. None where no bridge is left, a part's own
    system is still singular (a weight lost inside a part: two nearly closed valves in parallel
    into one dead part, a 2-edge cut), a coupling joins two parts, the parts' flows have no order
    in which every other bridge a part's sums carry comes first (a cycle of couplings), or a
    bridge's law at its new flow raises or is not finite. ``laws``, ``q``, ``h``: the Newton
    links' laws, flows and head losses at the iterate."""
    nl = d_inv.size
    cut = set(dangling_bridges(sc, ec, nf))
    while True:
        if not cut:
            return None
        is_cut = np.zeros(nl, dtype=bool)
        is_cut[sorted(cut)] = True
        member = _cut_parts(sc, ec, nf, is_cut)
        parts = sorted(set(member.tolist()) - {-1})
        below: defaultdict[int, list[tuple[int, int]]] = defaultdict(list)
        for pos in sorted(cut):
            a, b = int(sc[pos]), int(ec[pos])
            u = -1 if a < 0 else int(member[a])
            v = -1 if b < 0 else int(member[b])
            if u == v:
                return None
            below[u].append((v, pos))
            below[v].append((u, pos))
        if len(cut) != len(parts):
            return None
        up: dict[int, int] = {}
        """Each part's bridge towards the ground."""
        order: list[int] = []
        """The parts from the ground outward (breadth first)."""
        seen, queue = {-1}, deque([-1])
        while queue:
            u = queue.popleft()
            for v, pos in below[u]:
                if v not in seen:
                    seen.add(v)
                    up[v] = pos
                    order.append(v)
                    queue.append(v)
        if len(order) != len(parts):
            return None
        columns = _part_columns(member)
        sums = _part_sums(m21, columns, parts)
        coupled = [
            part
            for part in parts
            if any(not is_cut[p] or abs(x) != 1.0 for p, x in sums[part].items())
        ]
        if not coupled:
            break
        cut -= {up[part] for part in coupled}
    kept_inv = np.where(is_cut, 0.0, d_inv)
    kept = (m21 @ sp.diags(kept_inv) @ a12).tocoo()
    if np.any((kept.data != 0.0) & (member[kept.row] != member[kept.col])):
        return None
    k_matrix = kept.tocsr()
    owner = {up[part]: part for part in parts}
    needs = {part: {owner[p] for p in sums[part] if p != up[part]} for part in parts}
    """The parts whose bridges' flow changes a part's summed continuity carries besides its own:
    those hanging from it, and the part beyond the pipe on an active PRV's or PSV's held port
    where the valve's coupling puts that pipe's flow in this part's rows (the slice's review,
    C2-1: taken in breadth-first order alone, that part's could still be 0 here)."""
    dq = np.zeros(nl)
    done: set[int] = set()
    pending = list(reversed(order))  # the parts hanging from each part come first
    while pending:
        ready = [part for part in pending if needs[part] <= done]
        if not ready:
            return None  # the couplings and the bridges form a cycle: no part can go first
        for part in ready:
            bridge = up[part]
            terms = sums[part]
            if bridge not in terms:
                return None
            rows = columns[part]
            others = [sign * float(dq[p]) for p, sign in terms.items() if p != bridge]
            total = math.fsum([*(float(c) for c in continuity[rows]), *others])
            dq[bridge] = -total / terms[bridge]
            done.add(part)
        pending = [part for part in pending if part not in done]
    rhs = continuity - m21 @ (kept_inv * energy) + m21 @ np.where(is_cut, dq, 0.0)
    dh = np.zeros(nf)
    near = columns.get(-1, np.zeros(0, dtype=np.int64))
    if near.size:
        solved = _solve_linear(k_matrix[near][:, near].tocsc(), rhs[near])
        if solved is None:
            return None
        dh[near] = solved
    for part in order:
        bridge = up[part]
        a, b = int(sc[bridge]), int(ec[bridge])
        try:
            change = float(laws[bridge].evaluate(float(q[bridge] + dq[bridge]))[0]) - float(
                h[bridge]
            )
        except (ArithmeticError, ValueError):
            return None
        if not math.isfinite(change):
            return None
        # e + (h(Q + dQ) − h(Q)) − dH_start + dH_end = 0, the bridge's own energy equation.
        if a >= 0 and member[a] == part:
            far = a
            dh[far] = float(energy[bridge]) + change + (float(dh[b]) if b >= 0 else 0.0)
        else:
            far = b
            dh[far] = (float(dh[a]) if a >= 0 else 0.0) - float(energy[bridge]) - change
        rows = columns[part]
        rest = rows[rows != far]
        if rest.size:
            column = np.asarray(k_matrix[rest][:, [far]].todense()).ravel()
            solved = _solve_linear(k_matrix[rest][:, rest].tocsc(), rhs[rest] - column * dh[far])
            if solved is None:
                return None
            dh[rest] = solved
    dq_kept = -kept_inv * (energy + a12 @ dh)
    return dh, np.where(is_cut, dq, dq_kept)


def evaluate_each(
    laws: Sequence[LinkLaw], flows: FloatArray
) -> tuple[list[tuple[float, float]], dict[int, str]]:
    """Each law's (h, dh/dQ) at its flow, as the iteration evaluates them, where one of them
    raised ArithmeticError or ValueError: a correlation evaluated outside the arithmetic it
    can do at an extreme iterate (fluids' Clamond near Re 1e308, its ISO 5167-2 C at an
    infinite Re), at a fluid or a size at the schema's bounds. That law's values are NaN, so
    the iteration stops as diverged and names it (``NonFiniteLaw``), with the exception's name
    (its text is not quoted); an internal error (500) before 2026-11-03. Positions are the
    laws' (the Newton links'); a law that did not raise keeps its own values."""
    evaluated: list[tuple[float, float]] = []
    failed: dict[int, str] = {}
    for pos, (law, flow) in enumerate(zip(laws, flows, strict=True)):
        try:
            evaluated.append(law.evaluate(float(flow)))
        except (ArithmeticError, ValueError) as exc:
            evaluated.append((math.nan, math.nan))
            failed[pos] = type(exc).__name__
    return evaluated, failed


@dataclass
class GgaResult:
    heads: FloatArray
    """EGL per node, m; NaN for isolated nodes."""
    flows: FloatArray
    """Flow per link, m³/s; 0 for CLOSED, starved and isolated links."""
    iterations: int
    converged: bool
    max_continuity: float
    max_continuity_node: int | None
    max_energy: float
    max_energy_link: int | None
    message: str
    isolated_nodes: list[int] = field(default_factory=list)
    isolated_links: list[int] = field(default_factory=list)
    starved_links: list[int] = field(default_factory=list)
    """Control-valve links in a fixed mode whose supply or outlet side reaches no fixed head;
    they were treated as closed (module docstring)."""
    undetermined_links: list[int] = field(default_factory=list)
    """Active control-valve links whose solve is not determined (the solve was not attempted):
    in series with no fixed pressure between them, or passing a flow that cannot leave towards
    a fixed head (module docstring)."""
    undetermined_nodes: list[int] = field(default_factory=list)
    """Assigned-flow nodes (nonzero flow) in the part where the flows of the controls in
    ``undetermined_links`` meet with no fixed head (module docstring); [] otherwise."""
    undetermined_imbalance: float = 0.0
    """With ``undetermined_nodes``: the net flow those controls and nodes fix into that part,
    m³/s; zero when they balance, and then only the pressure there is undetermined."""
    floating_sections: list[list[int]] = field(default_factory=list)
    """The nodes of each floating part (module docstring), first node first. Their heads are
    relative: exact differences within the part, on an arbitrary level
    (FLOATING_REFERENCE_HEAD at the first node). They are not in ``isolated_nodes``."""
    disconnected_sections: list[list[int]] = field(default_factory=list)
    """The nodes of each part that no fixed head reaches and whose assigned flows do not sum to
    zero (module docstring): not solved (no heads, no flows), and not in ``isolated_nodes``.
    ``converged`` then says whether the rest of the network converged; the result is not a
    steady state of the whole network."""

    continuity_exceeded_node: int | None = None
    """The node of the largest continuity residual, of the iterate the result reports, that
    exceeds its stop tolerance (CONTINUITY_RTOL × the iterate's largest flow +
    CONTINUITY_ATOL; a residual that is not finite, or one compared with a tolerance that is not
    a number, counts as exceeding it, ``_largest_exceeding``); None when every one is within
    it. ``max_continuity_node`` is the largest residual's node whatever its size (with all
    residuals exactly 0, the first node), so the NOT_CONVERGED flag names this one instead
    (proposal vfd-slice2-discharge-pressure.md §2.11.10, fix (a))."""
    energy_exceeded_link: int | None = None
    """The link of the largest energy residual, of the iterate the result reports, that
    exceeds its stop tolerance (``energy_tolerances``; counted as for
    ``continuity_exceeded_node``); None when every one is within it."""

    nonfinite_laws: list[NonFiniteLaw] = field(default_factory=list)
    """Where the iteration diverged (``DIVERGED``): every link whose own law gave a value that
    is not a finite number at the iterate the result reports, in link order, each element once
    (``diverged_message`` names them); [] otherwise, and where only a balance overflowed."""

    nonfinite_balances: list[NonFiniteBalance] = field(default_factory=list)
    """Where the iteration diverged (``DIVERGED_BALANCE``) and no law, head offset or held head
    gave a value that is not a finite number: every link whose energy balance h − (H_start −
    H_end) is not one, in link order, each element once (``balance_message``); [] otherwise."""

    lost_weights: list[LostWeight] = field(default_factory=list)
    """Where the Newton step's Schur matrix was singular (``SINGULAR``): the links whose weight
    1/(dh/dQ) was lost in rounding and that lead from a part of the free nodes towards the
    fixed heads (``lost_weights``), in link order, each element once; [] otherwise, and where
    none was found."""
    smallest_share: SmallestShare | None = None
    """Where the step's matrix was singular and no lost weight was found: the weight that is the
    smallest share of a sum in the matrix (``smallest_share``; proposal solver-limits.md §5
    SB-2); None otherwise, and where no column has two weights."""
    largest_flow: LargestFlow | None = None
    """Where the step's matrix was singular and no lost weight was found: the iterate's largest
    flow in magnitude and its link (SB-2); None otherwise."""

    check_heads: FloatArray | None = None
    """EGL per node at the last finite iterate within CHECK_ITERATIONS (None if none)."""
    check_flows: FloatArray | None = None
    """Flow per link at that iterate."""

    still_converging: SteadyDecline | None = None
    """Where the iteration stopped at its iteration limit while still converging steadily
    (``steady_decline``; proposal loose-ends.md §3 CS-3): the decline that shows it; None
    otherwise, and wherever it stopped for another reason. It changes only words: the outer
    loop's message where it ends on this solve, at a state the status rules keep returning to or
    with no active control to take out of its active state, unless that message also says that
    no steady state exists or that controls are over-controlled (``status.run_outer_loop``,
    ``status._converging``)."""

    @property
    def floating_nodes(self) -> list[int]:
        return [v for section in self.floating_sections for v in section]


def jacobian_slopes(
    slopes: FloatArray,
    is_pipe: NDArray[np.bool_],
    start: NDArray[np.int64],
    end: NDArray[np.int64],
    n_nodes: int,
) -> FloatArray:
    """dh/dQ as used in the Jacobian (see JACOBIAN_FLOOR_RELATIVE).

    Pipes keep their slope. Every other link gets max(dh/dQ, 1e-6 × Σ slopes of the pipes
    at its start and end nodes); if no pipe touches it (not produced by the builder), the
    median pipe slope stands in for that sum.
    """
    pipe_slopes = np.where(is_pipe, slopes, 0.0)
    at_node = np.bincount(start, weights=pipe_slopes, minlength=n_nodes) + np.bincount(
        end, weights=pipe_slopes, minlength=n_nodes
    )
    series = at_node[start] + at_node[end]
    positive = pipe_slopes[pipe_slopes > 0]
    fallback = float(np.median(positive)) if positive.size else 0.0
    reference = np.where(series > 0, series, fallback)
    floor = np.maximum(JACOBIAN_FLOOR_RELATIVE * reference, JACOBIAN_FLOOR_ABSOLUTE)
    return np.where(is_pipe, np.maximum(slopes, JACOBIAN_FLOOR_ABSOLUTE), np.maximum(slopes, floor))


def energy_tolerances(h_start: FloatArray, h_end: FloatArray, loss: FloatArray) -> FloatArray:
    """The energy stop test's tolerance on each link, m: ENERGY_TOL + ENERGY_ROUNDOFF × the
    largest of |H_start|, |H_end| and |h(Q)|, the EGLs at the link's ends and its loss (see
    ENERGY_ROUNDOFF). Where 4ε × that value is below half a unit in the last place of
    ENERGY_TOL, the sum rounds to ENERGY_TOL itself."""
    largest = np.maximum(np.maximum(np.abs(h_start), np.abs(h_end)), np.abs(loss))
    return ENERGY_TOL + ENERGY_ROUNDOFF * largest


def _largest_exceeding(residuals: FloatArray, tolerances: FloatArray | float) -> int | None:
    """Position of the largest |residual| among those not within their tolerance, or None when
    every one is within it. A residual that is not finite is never within it: where the
    iteration overflowed, a link's heads or loss are infinite and so is its tolerance (and the
    continuity tolerance once the largest flow is), and |inf| ≤ inf would hold; nor is one
    compared with a tolerance that is not a number. Where the largest residual is not finite,
    the position is np.argmax's (the first NaN, else the first infinite one), the convergence
    report's (``max_continuity_node``, ``max_energy_link``)."""
    over = np.flatnonzero(~np.isfinite(residuals) | ~(np.abs(residuals) <= tolerances))
    if not over.size:
        return None
    return int(over[np.argmax(np.abs(residuals[over]))])


@dataclass(frozen=True)
class OffsetGroups:
    """Nodes merged by head-offset links: H_node = H_root − shift_node."""

    root: IntArray
    """Root node of each node's group (the node itself when it is in no group)."""
    shift: FloatArray
    """H_root − H_node, m (0 for roots)."""
    parent: IntArray
    """Parent node in the group's tree (−1 for roots)."""
    parent_link: IntArray
    """Offset link joining a node to its parent (−1 for roots)."""
    order: IntArray
    """Non-root grouped nodes, every parent before its children."""


def merge_offset_links(
    n_nodes: int,
    offset_links: IntArray,
    offsets: FloatArray,
    start: IntArray,
    end: IntArray,
    fixed: NDArray[np.bool_],
) -> OffsetGroups:
    """Group the nodes joined by offset links (h = H_start − H_end = offset) into trees.

    A group containing a fixed-head node is rooted there. Offset links that close a loop, or
    join two fixed heads, would over-determine the heads; the builder never makes them.
    """
    adjacency: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    for k, offset in zip(offset_links.tolist(), offsets.tolist(), strict=True):
        s, e = int(start[k]), int(end[k])
        adjacency[s].append((k, e, offset))  # H_e = H_s − offset
        adjacency[e].append((k, s, -offset))  # H_s = H_e + offset
    root = np.arange(n_nodes, dtype=np.int64)
    shift = np.zeros(n_nodes)
    parent = np.full(n_nodes, -1, dtype=np.int64)
    parent_link = np.full(n_nodes, -1, dtype=np.int64)
    order: list[int] = []
    seen: set[int] = set()
    for r in sorted(adjacency, key=lambda v: (not fixed[v], v)):
        if r in seen:
            continue
        seen.add(r)
        queue = deque([r])
        while queue:
            u = queue.popleft()
            for k, v, drop in adjacency[u]:
                if k == parent_link[u]:
                    continue
                if v in seen:
                    raise ValueError("head-offset links form a loop")
                if fixed[v]:
                    raise ValueError("head-offset links join two fixed heads")
                seen.add(v)
                root[v], parent[v], parent_link[v] = r, u, k
                shift[v] = shift[u] + drop
                order.append(v)
                queue.append(v)
    return OffsetGroups(root, shift, parent, parent_link, np.array(order, dtype=np.int64))


@dataclass(frozen=True)
class GroupLevels:
    """The group trees of ``OffsetGroups`` by depth, for the passes the GGA makes over them at
    every iterate. Each level keeps its nodes in ``order``'s order, so every sum below adds the
    same terms in the same order as a pass over ``order`` one node at a time: the results are
    bit-identical, with one array operation per level instead of one Python step per node."""

    levels: tuple[tuple[IntArray, IntArray, IntArray, NDArray[np.bool_]], ...]
    """Per depth (1 = children of a root, ...): nodes v, their parents u, the links k joining
    them, and whether k starts at u."""

    @classmethod
    def of(cls, groups: OffsetGroups, start: IntArray) -> "GroupLevels":
        depth = np.zeros(groups.root.size, dtype=np.int64)
        for v in groups.order.tolist():  # parents before children
            depth[v] = depth[groups.parent[v]] + 1
        order = groups.order
        levels = []
        for d in range(1, int(depth[order].max(initial=0)) + 1):
            v = order[depth[order] == d]
            u, k = groups.parent[v], groups.parent_link[v]
            levels.append((v, u, k, start[k] == u))
        return cls(tuple(levels))

    def shifts(self, link_offsets: FloatArray, n_nodes: int) -> FloatArray:
        """Shifts H_root − H_node for new offsets (indexed by link) on the same group trees:
        shift_v = shift_u ± offset_k, parents before children."""
        shift = np.zeros(n_nodes)
        for v, u, k, forward in self.levels:
            shift[v] = shift[u] + np.where(forward, link_offsets[k], -link_offsets[k])
        return shift

    def subtree_flows(self, q_all: FloatArray, net: FloatArray, end: IntArray) -> None:
        """Set each offset link's flow from the continuity of the subtree below it (``net``:
        net inflow per node from every other link, accumulated in place): children before
        parents, Q_k = −net_v if k ends at v else net_v, then net_u += net_v."""
        for v, u, k, _ in reversed(self.levels):
            v_rev, u_rev, k_rev = v[::-1], u[::-1], k[::-1]  # ``order`` reversed, as one by one
            net_v = net[v_rev]
            q_all[k_rev] = np.where(end[k_rev] == v_rev, -net_v, net_v)
            np.add.at(net, u_rev, net_v)


def assigned_balance(demands: Sequence[float]) -> tuple[float, bool]:
    """The net assigned flow of a part, m³/s, and whether it is zero to the continuity
    tolerance (CONTINUITY_RTOL × the largest of them + CONTINUITY_ATOL): only then can a part
    that no fixed head reaches carry them (module docstring)."""
    total = math.fsum(demands)
    scale = max((abs(d) for d in demands), default=0.0)
    return total, abs(total) <= CONTINUITY_RTOL * scale + CONTINUITY_ATOL


def _assigned_words(demand: float) -> str:
    """An assigned flow in words: 'takes 0.01 m³/s out of the network'."""
    if demand > 0.0:
        return f"takes {demand:.6g} m³/s out of the network"
    return f"supplies {-demand:.6g} m³/s into the network"


def assigned_flow_terms(network: SolverNetwork, nodes: Sequence[int]) -> str:
    """The assigned flows of these nodes in words: "'D1' takes 0.01 m³/s out of the network"."""
    return ", ".join(
        f"'{network.nodes[v].component_id}' {_assigned_words(network.nodes[v].demand)}"
        for v in nodes
    )


def assigned_flow_list(network: SolverNetwork, nodes: Sequence[int]) -> tuple[str, int]:
    """The nonzero assigned flows of these nodes in words, as a list ("'D1' (takes 0.01 m³/s
    out of the network) and 'S1' (supplies 0.01 m³/s into the network)"), and their number."""
    found = [network.nodes[v] for v in nodes]
    terms = [f"'{n.component_id}' ({_assigned_words(n.demand)})" for n in found if n.demand]
    if len(terms) <= 1:
        return "".join(terms), len(terms)
    return ", ".join(terms[:-1]) + " and " + terms[-1], len(terms)


def disconnected_message(network: SolverNetwork, sections: Sequence[Sequence[int]]) -> str:
    """Why a solve with ``GgaResult.disconnected_sections`` has no steady state."""
    listed, count = assigned_flow_list(network, [v for section in sections for v in section])
    which, carried = (
        ("node", "that flow") if count == 1 else ("nodes", "their flows, which do not balance")
    )
    return (
        f"no reservoir or reference node reaches assigned-flow {which} {listed} through open "
        f"elements, so no steady state carries {carried} (an assigned-flow node fixes a flow, "
        "not a pressure; EPANET reports such a part as disconnected)"
    )


def _held_node(state: LinkState, start: int, end: int) -> int:
    return end if state.mode is LinkMode.FIXED_DOWNSTREAM_HEAD else start


def _supply_side(state: LinkState, start: int, end: int) -> list[int]:
    """Nodes whose part must reach a fixed head for the control valve to pass its flow."""
    if state.mode is LinkMode.FIXED_FLOW:
        return [start, end] if state.value != 0.0 else []
    return [start] if state.mode is LinkMode.FIXED_DOWNSTREAM_HEAD else [end]


def _drives_circulation(state: LinkState, labels: IntArray, start: int, end: int) -> bool:
    """An active FCV with a nonzero setpoint and both ports in one part (``labels``): the flow
    it forces runs around that part, so the part needs no fixed head to supply it."""
    return (
        state.mode is LinkMode.FIXED_FLOW
        and state.value != 0.0
        and int(labels[start]) == int(labels[end])
    )


def circulating_parts(
    network: SolverNetwork,
    states: Sequence[LinkState],
    labels: IntArray,
    parts: set[int],
    skip: set[int],
) -> set[int]:
    """The parts (values of ``labels``, the parts joined by NORMAL links) among ``parts`` that
    cannot carry zero flow (module docstring): one holds a nonzero assigned flow, or an active
    FCV that drives a circulation (links in ``skip`` are left out), or a loop of NORMAL links
    whose zero-flow heads h(0) do not close up. At zero flow every NORMAL link drops h(0),
    H_end = H_start − h(0); the heads follow along a spanning tree of each part, and every other
    link closes a loop on which they must agree to within ZERO_FLOW_HEAD_TOL."""
    zeros = np.zeros(len(network.links))
    circulating: set[int] = {
        int(labels[node.index])
        for node in network.nodes
        if node.demand != 0.0 and int(labels[node.index]) in parts
    }
    adjacency: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for link, state in zip(network.links, states, strict=True):
        part = int(labels[link.start])
        if part not in parts or link.index in skip:
            continue
        if _drives_circulation(state, labels, link.start, link.end):
            circulating.add(part)
        elif state.mode is LinkMode.NORMAL:
            law = law_of(link, state)
            h0 = law.head(zeros) if isinstance(law, HeadOffsetLaw) else law.evaluate(0.0)[0]
            adjacency[link.start].append((link.end, -h0))
            adjacency[link.end].append((link.start, h0))
    level: dict[int, float] = {}
    for root in sorted(adjacency):
        if root in level:
            continue
        level[root] = 0.0
        stack = [root]
        while stack:
            u = stack.pop()
            for v, step in adjacency[u]:
                if v not in level:
                    level[v] = level[u] + step
                    stack.append(v)
                elif abs(level[u] + step - level[v]) > ZERO_FLOW_HEAD_TOL:
                    circulating.add(int(labels[u]))
    return circulating


def _solve_linear(lhs: sp.csc_matrix, rhs: FloatArray) -> FloatArray | None:
    """x with lhs·x = rhs (SuperLU, ``splu``), or None if lhs is exactly singular (module
    docstring: no dependence on the warning filters)."""
    try:
        factor = splu(lhs)
    except RuntimeError as exc:
        if "singular" in str(exc):
            return None
        raise
    return np.asarray(factor.solve(rhs), dtype=np.float64)


def _not_converged(
    n: int,
    m: int,
    message: str,
    isolated: list[int],
    starved: list[int],
    undetermined: list[int],
    nodes: list[int] | None = None,
    imbalance: float = 0.0,
) -> GgaResult:
    return GgaResult(
        heads=np.full(n, np.nan),
        flows=np.zeros(m),
        iterations=0,
        converged=False,
        max_continuity=0.0,
        max_continuity_node=None,
        max_energy=0.0,
        max_energy_link=None,
        message=message,
        isolated_nodes=isolated,
        starved_links=starved,
        undetermined_links=undetermined,
        undetermined_nodes=nodes or [],
        undetermined_imbalance=imbalance,
    )


def _fed_message(
    network: SolverNetwork,
    states: Sequence[LinkState],
    labels: IntArray,
    part: int,
    controls: list[int],
    fed: list[int],
) -> tuple[str, float]:
    """The message of a solve whose controls in fixed modes (``controls``) meet assigned-flow
    nodes (``fed``) in a part that no fixed head reaches (module docstring), and the net flow
    they fix into that part, m³/s."""
    links = network.links
    terms: list[str] = []
    fixed_in = 0.0
    for j in controls:
        link, state = links[j], states[j]
        into = int(labels[link.end]) == part
        if state.mode is LinkMode.FIXED_FLOW:
            fixed_in += state.value if into else -state.value
            way = "into" if into else "out of"
            terms.append(f"'{link.key}' passes {state.value:.6g} m³/s {way} it")
        else:  # a PRV draws from its inlet side, a PSV delivers to its outlet side
            terms.append(f"'{link.key}' {'delivers into' if into else 'draws from'} it")
    total = math.fsum(network.nodes[v].demand for v in fed)
    pump = any(links[j].kind is LinkKind.PUMP for j in controls)
    what = "controls" if pump else "control valves"
    names = ", ".join(f"'{links[j].key}'" for j in controls)
    nodes = ", ".join(f"'{network.nodes[v].component_id}'" for v in fed)
    message = (
        f"the flows that {what} {names} and assigned-flow node(s) {nodes} fix meet in a part of "
        f"the network that no reservoir or reference node reaches ({', '.join(terms)}; "
        f"{assigned_flow_terms(network, fed)}): they hold no steady state unless those flows "
        "balance, and then nothing fixes the pressure there"
    )
    return message, fixed_in - total


def solve_gga(
    network: SolverNetwork,
    states: Sequence[LinkState],
    *,
    tolerance: float,
    max_iterations: int,
    initial_flows: FloatArray | None = None,
    bridges: BridgeSteps | None = None,
) -> GgaResult:
    """One inner solve with link modes fixed. Non-convergence is reported, not raised.

    A diverging iterate can overflow; numpy is told not to warn about it (``np.errstate``,
    which numpy keeps in a context variable, so it is thread-safe): the iteration tests its
    values for finiteness and reports the failure itself, whatever the warning filters.

    ``bridges``: where SuperLU finds a step singular, whether to take the bridge step
    (``bridge_step``) where one is available, and the record of those met and taken (proposal
    solver-limits.md §5 SB-1; ``status.run_outer_loop``); None to take none and record none."""
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        return _solve_gga(
            network,
            states,
            tolerance=tolerance,
            max_iterations=max_iterations,
            initial_flows=initial_flows,
            bridges=bridges,
        )


def _solve_gga(
    network: SolverNetwork,
    states: Sequence[LinkState],
    *,
    tolerance: float,
    max_iterations: int,
    initial_flows: FloatArray | None,
    bridges: BridgeSteps | None = None,
) -> GgaResult:
    nodes, links = network.nodes, network.links
    n, m = len(nodes), len(links)
    if len(states) != m:
        raise ValueError("one LinkState per link is required")

    boundary = np.array([node.fixed_head is not None for node in nodes], dtype=bool)
    h_fixed = np.array([node.fixed_head or 0.0 for node in nodes], dtype=np.float64)
    demand = np.array([node.demand for node in nodes], dtype=np.float64)
    assigned = [int(v) for v in np.flatnonzero(demand != 0.0)]  # nonzero assigned flows
    start = np.array([link.start for link in links], dtype=np.int64)
    end = np.array([link.end for link in links], dtype=np.int64)
    normal = np.array([s.mode is LinkMode.NORMAL for s in states], dtype=bool)
    special = [k for k, s in enumerate(states) if s.mode not in (LinkMode.NORMAL, LinkMode.CLOSED)]
    head_fixing = [k for k in special if states[k].mode in HEAD_FIXING_MODES]
    held = {k: _held_node(states[k], int(start[k]), int(end[k])) for k in head_fixing}
    if len(set(held.values())) != len(held) or any(boundary[v] for v in held.values()):
        raise ValueError("a held control-valve node must be a free node held by one valve")
    q_init = (
        np.array([link.initial_flow for link in links], dtype=np.float64)
        if initial_flows is None
        else np.asarray(initial_flows, dtype=np.float64).copy()
    )

    # Parts that reach a fixed or held head through NORMAL links; everything else is isolated.
    adjacency = sp.coo_matrix(
        (np.ones(int(normal.sum())), (start[normal], end[normal])), shape=(n, n)
    ).tocsr()
    labels = np.asarray(connected_components(adjacency, directed=False)[1], dtype=np.int64)
    starved: list[int] = []
    while True:
        grounded = boundary.copy()
        for k, v in held.items():
            if k not in starved:
                grounded[v] = True
        reaches_head = np.isin(labels, np.unique(labels[grounded]))
        live = [k for k in special if k not in starved]
        problem: tuple[int, int] | None = None
        for k in live:
            side = _supply_side(states[k], int(start[k]), int(end[k]))
            cut = [v for v in side if not reaches_head[v]]
            if cut and not _drives_circulation(states[k], labels, int(start[k]), int(end[k])):
                problem = (k, cut[0])
                break
        if problem is None:
            break
        k, v = problem
        others = [
            j
            for j in live
            if j != k
            and _supply_side(states[j], int(start[j]), int(end[j]))
            and not _drives_circulation(states[j], labels, int(start[j]), int(end[j]))
            and labels[v] in (labels[start[j]], labels[end[j]])
        ]
        fed = [u for u in assigned if labels[u] == labels[v]]
        if fed:
            # Assigned flows where the control's flow goes or comes from (module docstring).
            message, imbalance = _fed_message(
                network, states, labels, int(labels[v]), [k, *others], fed
            )
            return _not_converged(
                n,
                m,
                message,
                [int(i) for i in np.flatnonzero(~reaches_head)],
                starved,
                [k, *others],
                fed,
                imbalance,
            )
        if others:
            names = ", ".join(links[j].key for j in [k, *others])
            message = (
                f"the pressure between controls {names} is undetermined: no reservoir or "
                "reference node fixes it, so they cannot all hold their setpoints"
                if any(links[j].kind is LinkKind.PUMP for j in [k, *others])
                else f"the pressure between control valves {names} is undetermined: no "
                "reservoir or reference node fixes it, so the valves cannot all hold their "
                "setpoints"
            )
            return _not_converged(
                n,
                m,
                message,
                [int(i) for i in np.flatnonzero(~reaches_head)],
                starved,
                [k, *others],
            )
        starved.append(k)

    # Floating parts: no fixed head reaches them, but they cannot sit at zero flow. One node of
    # each is held at an arbitrary head, so its flows and head differences are solved. A part
    # whose assigned flows do not sum to zero has no steady state: it is disconnected.
    unreached = {int(x) for x in np.unique(labels[~reaches_head])}
    floating_sections: list[list[int]] = []
    disconnected_sections: list[list[int]] = []
    for part in circulating_parts(network, states, labels, unreached, set(starved)):
        members = [int(v) for v in np.flatnonzero(labels == part)]
        if assigned and not assigned_balance(demand[members].tolist())[1]:
            disconnected_sections.append(members)
            continue
        floating_sections.append(members)
        grounded[members[0]] = True
        h_fixed[members[0]] = FLOATING_REFERENCE_HEAD
    floating_sections.sort()
    disconnected_sections.sort()
    reaches_head = np.isin(labels, np.unique(labels[grounded]))
    cut_off = np.zeros(n, dtype=bool)
    for section in disconnected_sections:
        cut_off[section] = True

    # A held node's valve passes a determined flow only if that flow can leave its part towards
    # a fixed head, directly or through other held valves (module docstring).
    live_held = {k: v for k, v in held.items() if k not in starved}
    anchored = {int(x) for x in np.unique(labels[boundary])}
    anchored |= {int(labels[section[0]]) for section in floating_sections}
    grew = True
    while grew:
        grew = False
        for k, v in live_held.items():
            u = int(start[k]) if v == int(end[k]) else int(end[k])
            if int(labels[v]) not in anchored and int(labels[u]) in anchored:
                anchored.add(int(labels[v]))
                grew = True
    loose = sorted(k for k, v in live_held.items() if int(labels[v]) not in anchored)
    if loose:
        names = ", ".join(links[k].key for k in loose)
        return _not_converged(
            n,
            m,
            f"the flow through control valve(s) {names} is undetermined: the flow each passes "
            "returns to it around a loop that no reservoir or reference node anchors, so any "
            "flow around that loop holds its setpoint",
            [int(i) for i in np.flatnonzero(~reaches_head)],
            starved,
            loose,
        )

    fixed = grounded
    live_special = [k for k in special if k not in starved]
    solve_links = np.flatnonzero(normal & reaches_head[start])
    free = reaches_head & ~fixed
    # Continuity is checked at every free node, and at the held node of each floating part
    # (its balance is not imposed: it closes through the rest of the part's continuity).
    checked = free.copy()
    for section in floating_sections:
        checked[section[0]] = True
    free_nodes = np.flatnonzero(checked)
    component_ids: dict[str, int] = {}
    node_component = np.array(
        [component_ids.setdefault(nodes[v].component_id, len(component_ids)) for v in free_nodes],
        dtype=np.int64,
    )

    heads = np.full(n, np.nan)
    flows = np.zeros(m)
    isolated_nodes = [int(i) for i in np.flatnonzero(~reaches_head & ~cut_off)]
    isolated_links = [
        int(k) for k in np.flatnonzero(normal & ~reaches_head[start] & ~cut_off[start])
    ]

    # Head-offset links merge their nodes into groups (structure only; shifts per iterate).
    is_offset = np.array(
        [isinstance(law_of(links[k], states[k]), HeadOffsetLaw) for k in solve_links.tolist()],
        dtype=bool,
    )
    offset_links = solve_links[is_offset]
    newton = solve_links[~is_offset]
    offset_laws: list[HeadOffsetLaw] = []
    for k in offset_links.tolist():
        law = law_of(links[k], states[k])
        assert isinstance(law, HeadOffsetLaw)
        offset_laws.append(law)
    groups = merge_offset_links(n, offset_links, np.zeros(offset_links.size), start, end, fixed)
    levels = GroupLevels.of(groups, start)
    offset_arrays = HeadOffsetArrays(offset_laws)
    root = groups.root
    grouped = np.zeros(n, dtype=bool)
    grouped[groups.order] = True
    grouped[root[groups.order]] = True
    if any(grouped[v] for v in held.values()):
        raise ValueError("a held control-valve node must not be joined by head-offset links")
    root_fixed = fixed[root]
    unknown = np.flatnonzero(free & (root == np.arange(n)))  # one head unknown per free group
    col = np.full(n, -1, dtype=np.int64)
    col[unknown] = np.arange(unknown.size)
    nl, nf = newton.size, unknown.size

    s, e = start[newton], end[newton]
    sc, ec = col[root[s]], col[root[e]]
    rows = np.concatenate([np.flatnonzero(sc >= 0), np.flatnonzero(ec >= 0)])
    cols = np.concatenate([sc[sc >= 0], ec[ec >= 0]])
    vals = np.concatenate([-np.ones(int((sc >= 0).sum())), np.ones(int((ec >= 0).sum()))])
    a12 = sp.csr_matrix((vals, (rows, cols)), shape=(nl, nf))  # duplicates are summed
    a21 = a12.T.tocsr()
    laws = [law_of(links[k], states[k]) for k in newton.tolist()]
    is_pipe = np.array([links[k].kind is LinkKind.CONNECTION for k in newton], dtype=bool)
    grouped_free = reaches_head & ~root_fixed
    node_col = col[root]
    in_rows = np.flatnonzero(node_col >= 0)
    demand_rows = np.bincount(node_col[in_rows], weights=demand[in_rows], minlength=nf)

    # The Newton link in series with each offset link at its end node (a branch leg's port
    # node joins the leg and one pipe): it takes the offset's own-flow slope in the Jacobian.
    at_node: dict[int, list[int]] = defaultdict(list)
    for pos, k in enumerate(newton.tolist()):
        at_node[int(start[k])].append(pos)
        at_node[int(end[k])].append(pos)
    series = np.array(
        [
            at_node[int(end[k])][0] if len(at_node[int(end[k])]) == 1 else -1
            for k in offset_links.tolist()
        ],
        dtype=np.int64,
    )
    in_series = series >= 0
    series_pos = series[in_series]

    fixed_flow = [k for k in live_special if states[k].mode is LinkMode.FIXED_FLOW]
    live_head_fixing = [k for k in live_special if k in held]
    # Held heads that depend on a Newton link's flow (the port's velocity head): that link,
    # its position among the Newton links, and +1 / −1 if the held node is its end / start.
    newton_position = {int(k): pos for pos, k in enumerate(newton.tolist())}
    held_reference: list[tuple[int, int, float]] = []
    for k in live_head_fixing:
        r = states[k].reference_link
        if r >= 0 and states[k].coefficient != 0.0 and r in newton_position:
            sign = 1.0 if int(end[r]) == held[k] else -1.0 if int(start[r]) == held[k] else 0.0
            if sign:
                held_reference.append((k, newton_position[r], sign))
    # The continuity row of a live PRV's or PSV's other port carries the flow of the pipe on
    # its held port (module docstring): m21 = A21 + that coupling, used in the Newton step.
    c_rows: list[int] = []
    c_cols: list[int] = []
    c_vals: list[float] = []
    for k in live_head_fixing:
        v = held[k]
        u = int(start[k]) if v == int(end[k]) else int(end[k])
        if node_col[u] < 0:
            continue
        for pos in np.flatnonzero((s == v) | (e == v)).tolist():
            c_rows.append(int(node_col[u]))
            c_cols.append(int(pos))
            c_vals.append(1.0 if int(e[pos]) == v else -1.0)
    m21 = (a21 + sp.csr_matrix((c_vals, (c_rows, c_cols)), shape=(nf, nl))).tocsr()

    def special_flows(q_newton: FloatArray) -> FloatArray:
        """Flows of the live control valves in fixed modes, from the current iterate."""
        q_sp = np.zeros(m)
        for k in fixed_flow:
            q_sp[k] = states[k].value
        inflow = (
            np.bincount(e, weights=q_newton, minlength=n)
            - np.bincount(s, weights=q_newton, minlength=n)
            + np.bincount(end, weights=q_sp, minlength=n)
            - np.bincount(start, weights=q_sp, minlength=n)
        )
        for k in live_head_fixing:
            # Net inflow into the held node from its other links, less its demand (0: a valve
            # port is never an assigned-flow node's).
            balance = float(inflow[held[k]] - demand[held[k]])
            # PRV: it supplies what leaves its outlet node; PSV: it passes what arrives.
            q_sp[k] = -balance if states[k].mode is LinkMode.FIXED_DOWNSTREAM_HEAD else balance
        return q_sp

    def full_flows(q_newton: FloatArray, q_sp: FloatArray) -> FloatArray:
        """Flows on every link: Newton and control-valve flows, then offset links from
        continuity inside their groups."""
        q_all = q_sp.copy()
        q_all[newton] = q_newton
        net = (
            np.bincount(end, weights=q_all, minlength=n)
            - np.bincount(start, weights=q_all, minlength=n)
            - demand
        )  # inflow from every link but the offset links (still 0 here), less the demand
        # Continuity of each subtree: its net inflow + flow in through its offset link = 0.
        levels.subtree_flows(q_all, net, end)
        return q_all

    def known_heads(q_all: FloatArray) -> tuple[FloatArray, FloatArray]:
        """Offsets per link and the known part of every head (fixed/held roots − shift)."""
        link_offsets = np.zeros(m)
        link_offsets[offset_links] = offset_arrays.heads(q_all)
        h_root = h_fixed.copy()
        for k in live_head_fixing:
            h_root[held[k]] = states[k].head(q_all)
        shift = levels.shifts(link_offsets, n)
        return link_offsets, np.where(root_fixed, h_root[root], 0.0) - shift

    def full_heads(h_unknown: FloatArray, known: FloatArray) -> FloatArray:
        h = np.full(n, np.nan)
        h[reaches_head] = known[reaches_head]
        h[grouped_free] += h_unknown[col[root[grouped_free]]]
        return h

    disconnected = (
        f"; not solved: {disconnected_message(network, disconnected_sections)}"
        if disconnected_sections
        else ""
    )
    if solve_links.size == 0 and not live_special:
        _, known = known_heads(np.zeros(m))
        heads[fixed] = known[fixed]
        return GgaResult(
            heads=heads,
            flows=flows,
            iterations=0,
            converged=True,
            max_continuity=0.0,
            max_continuity_node=None,
            max_energy=0.0,
            max_energy_link=None,
            message="no flow paths to solve" + disconnected,
            isolated_nodes=isolated_nodes,
            isolated_links=isolated_links,
            starved_links=starved,
            floating_sections=floating_sections,
            disconnected_sections=disconnected_sections,
        )

    q = q_init[newton].copy()
    h_free = np.zeros(nf)
    q_prev: FloatArray | None = None
    known = np.zeros(n)
    dq_max = np.inf
    recent: deque[float] = deque(maxlen=STEADY_DECLINE_ITERATIONS + 1)
    """The largest flow change of the last iterations, for ``steady_decline`` (words only)."""
    recent_energy: deque[float] = deque(maxlen=STEADY_DECLINE_ITERATIONS + 1)
    """The largest energy residual of the same iterates, one for each change in ``recent``: the
    iterate that change leads to (words only)."""
    still: SteadyDecline | None = None
    iterations = 0
    converged = False
    message = ""
    energy_all = np.zeros(solve_links.size)
    continuity_all = np.zeros(free_nodes.size)
    energy_tol = np.full(solve_links.size, ENERGY_TOL)
    continuity_tol = CONTINUITY_ATOL
    check_heads: FloatArray | None = None
    check_flows: FloatArray | None = None
    nonfinite: list[NonFiniteLaw] = []
    balances: list[NonFiniteBalance] = []
    singular: list[LostWeight] = []
    smallest: SmallestShare | None = None
    largest: LargestFlow | None = None
    # The component that fixes each fixed or held head, for a balance that overflows from it.
    holders = {v: nodes[v].component_id for v in np.flatnonzero(boundary).tolist()}
    holders |= {held[k]: _element_id(links[k]) for k in live_head_fixing}

    def nonfinite_balances(
        h_all: FloatArray, h_links: FloatArray, q_all: FloatArray
    ) -> list[NonFiniteBalance]:
        """The links whose energy balance is not a finite number in this iterate
        (``NonFiniteBalance``), in link order, each element once."""
        named: dict[str, NonFiniteBalance] = {}
        for pos, k in enumerate(solve_links.tolist()):
            if math.isfinite(energy_all[pos]):
                continue
            u, v = int(start[k]), int(end[k])
            loss, h_u, h_v = float(h_links[k]), float(h_all[u]), float(h_all[v])
            at_u, at_v = _holder_needed(loss, h_u, h_v)
            item = NonFiniteBalance(
                link=k,
                element_id=_element_id(links[k]),
                flow=float(q_all[k]),
                loss=loss,
                start_head=h_u,
                end_head=h_v,
                start_holder=holders.get(u) if at_u else None,
                end_holder=holders.get(v) if at_v else None,
            )
            named.setdefault(item.element_id, item)
        return list(named.values())

    def nonfinite_laws(
        h: FloatArray,
        d: FloatArray,
        q_all: FloatArray,
        link_offsets: FloatArray,
        failed: dict[int, str],
    ) -> list[NonFiniteLaw]:
        """The links whose own law is not a finite number in this iterate (``NonFiniteLaw``),
        in link order, each element once (a branch's legs are one component); ``failed``: the
        Newton positions whose law raised (``evaluate_each``)."""
        found: dict[int, NonFiniteLaw] = {}
        for pos, k in enumerate(newton.tolist()):
            bad_h, bad_d = not math.isfinite(h[pos]), not math.isfinite(d[pos])
            if bad_h or bad_d:
                value = (
                    f"head loss and slope dh/dQ, whose computation raised {failed[pos]},"
                    if pos in failed
                    else "head loss and slope dh/dQ"
                    if bad_h and bad_d
                    else "head loss"
                    if bad_h
                    else "slope dh/dQ"
                )
                found[k] = nonfinite_law(links[k], laws[pos], float(q_all[k]), value)
        for law, k in zip(offset_laws, offset_links.tolist(), strict=True):
            if not math.isfinite(link_offsets[k]):
                q_ref = float(q_all[law.reference if law.reference >= 0 else k])
                found[k] = nonfinite_law(links[k], None, q_ref, "head offset")
        for k in live_head_fixing:
            if not math.isfinite(states[k].head(q_all)):
                r = states[k].reference_link
                found[k] = nonfinite_law(
                    links[k], None, float(q_all[r if r >= 0 else k]), "held head"
                )
        named: dict[str, NonFiniteLaw] = {}
        for k in sorted(found):
            named.setdefault(found[k].element_id, found[k])
        return list(named.values())

    for it in range(max_iterations + 1):
        check_budget()  # a request's deadline or cancellation (budget.py)
        q_sp = special_flows(q)
        q_all = full_flows(q, q_sp)
        if q_prev is not None:
            dq_max = float(np.max(np.abs(q_all - q_prev)))
            recent.append(dq_max)
        q_prev = q_all
        link_offsets, known = known_heads(q_all)
        h0 = known[e] - known[s]
        failed: dict[int, str] = {}
        try:
            evaluated = [law.evaluate(float(qk)) for law, qk in zip(laws, q, strict=True)]
        except (ArithmeticError, ValueError):
            evaluated, failed = evaluate_each(laws, q)
        h = np.fromiter((v[0] for v in evaluated), dtype=np.float64, count=nl)
        d = np.fromiter((v[1] for v in evaluated), dtype=np.float64, count=nl)
        energy = h + a12 @ h_free + h0
        sp_inflow = np.bincount(end, weights=q_sp, minlength=n) - np.bincount(
            start, weights=q_sp, minlength=n
        )
        supply = np.bincount(node_col[in_rows], weights=sp_inflow[in_rows], minlength=nf)
        continuity = a21 @ q + supply - demand_rows
        # Residuals of the whole network in this state (offset links and merged nodes too).
        h_all = full_heads(h_free, known)
        h_links = link_offsets.copy()
        h_links[newton] = h
        energy_all = h_links[solve_links] - (h_all[start[solve_links]] - h_all[end[solve_links]])
        energy_tol = energy_tolerances(
            h_all[start[solve_links]], h_all[end[solve_links]], h_links[solve_links]
        )
        inflow = np.bincount(end, weights=q_all, minlength=n) - np.bincount(
            start, weights=q_all, minlength=n
        )
        continuity_all = inflow[free_nodes] - demand[free_nodes]
        q_scale = float(np.max(np.abs(q_all)))  # the current iterate's flows (see above)
        continuity_tol = CONTINUITY_RTOL * q_scale + CONTINUITY_ATOL
        if not (np.all(np.isfinite(energy_all)) and np.all(np.isfinite(d))):
            # Name the laws that gave the values that are not finite numbers (CLAUDE.md D7: the
            # flag names where the solve failed; the largest residual can lie elsewhere).
            nonfinite = nonfinite_laws(h, d, q_all, link_offsets, failed)
            if nonfinite:
                message = diverged_message(nonfinite)
            else:
                # Every law, offset and held head is finite, so an energy balance is not
                # (method 1.6.2): named in a list of its own, never as a law.
                balances = nonfinite_balances(h_all, h_links, q_all)
                message = balance_message(balances)
            break
        if 0 < it <= CHECK_ITERATIONS and np.all(np.isfinite(h_all[reaches_head])):
            check_heads, check_flows = h_all.copy(), q_all.copy()
        max_c = float(np.max(np.abs(continuity_all), initial=0.0))
        max_component = float(
            np.max(
                np.abs(np.bincount(node_component, weights=continuity_all)),
                initial=0.0,
            )
        )
        max_e = float(np.max(np.abs(energy_all), initial=0.0))
        if it > 0:
            recent_energy.append(max_e)  # this iterate's, as ``recent``'s last change above
        flow_stop = tolerance * q_scale + CONTINUITY_ATOL  # the largest flow change allowed
        if (
            it > 0
            and dq_max <= flow_stop
            and max(max_c, max_component) <= continuity_tol
            and bool(np.all(np.abs(energy_all) <= energy_tol))
        ):
            converged = True
            message = f"converged in {iterations} iterations{disconnected}"
            break
        if it == max_iterations:
            message = (
                f"not converged after {max_iterations} iterations (largest flow change "
                f"{dq_max:.3g} m³/s, continuity residual {max_c:.3g} m³/s, energy residual "
                f"{max_e:.3g} m)"
            )
            largest_e = int(np.argmax(np.abs(energy_all))) if energy_all.size else None
            farthest = True
            if largest_e is not None:
                # No link farther outside its own tolerance than the largest residual's link,
                # |e_j| / tol_j > |e_max| / tol_max cross-multiplied (``steady_decline``;
                # proposal solver-limits.md §3 D3).
                e_abs = np.abs(energy_all)
                farther = e_abs * energy_tol[largest_e] > e_abs[largest_e] * energy_tol
                farthest = not bool(np.any(farther))
            still = steady_decline(
                recent,
                q_scale,
                max_iterations,
                flow_stop,
                energies=recent_energy,
                energy_met=bool(np.all(np.abs(energy_all) <= energy_tol)),  # the stop test's
                energy_tol=float(energy_tol[largest_e]) if largest_e is not None else ENERGY_TOL,
                energy_farthest=farthest,
            )
            break
        extra = np.zeros(nl)
        own = offset_arrays.own_slopes(q_all)[in_series]
        np.add.at(extra, series_pos, np.where(own < 0.0, 0.0, own))  # a negative one stays lagged
        for k, pos, sign in held_reference:
            # H_set = value + c Q_ref² enters the reference pipe's energy residual with the
            # sign of the held node's end; added when it stabilizes (flow toward the held node,
            # a PSV), lagged otherwise (a PRV: converges exactly when its setpoint is feasible).
            st = states[k]
            q_ref = float(q_all[st.reference_link])
            extra[pos] += max(sign * 2.0 * st.coefficient * q_ref, 0.0)
        slopes = jacobian_slopes(d + extra, is_pipe, s, e, n)
        d_inv = 1.0 / slopes
        if nf:
            lhs = (m21 @ sp.diags(d_inv) @ a12).tocsc()
            solved = _solve_linear(lhs, continuity - m21 @ (d_inv * energy))
            if solved is None:
                if bridges is not None:
                    # The step with every dangling bridge cut (proposal solver-limits.md §5
                    # SB-1; method 1.6.7): taken where this run takes it, otherwise only
                    # counted, the solve stopping here as before (``status.run_outer_loop``).
                    step = bridge_step(d_inv, sc, ec, nf, m21, a12, continuity, energy, laws, q, h)
                    if step is not None and all(np.all(np.isfinite(x)) for x in step):
                        if bridges.take:
                            bridges.taken += 1
                            h_free += step[0]
                            q += step[1]
                            iterations = it + 1
                            continue
                        bridges.available += 1
                # Name the links whose weight was lost in rounding (method 1.6.2); the step
                # itself is unchanged. With none found, the facts that hold without a
                # threshold (method 1.6.7, SB-2): the smallest share of a sum, and the
                # iterate's largest flow.
                named_lost: dict[str, LostWeight] = {}
                for pos in lost_weights(d_inv, sc, ec, nf):
                    k, flow = int(newton[pos]), float(q[pos])
                    coefficient = law_coefficient(laws[pos], flow)
                    item = LostWeight(
                        link=k,
                        element_id=_element_id(links[k]),
                        flow=flow,
                        slope=float(slopes[pos]),
                        coefficient=coefficient[1] if coefficient else None,
                        coefficient_name=coefficient[0] if coefficient else "",
                    )
                    named_lost.setdefault(item.element_id, item)
                singular = list(named_lost.values())
                if not singular:
                    weakest = smallest_share(d_inv, sc, ec, nf)
                    if weakest is not None:
                        pos, share = weakest
                        k = int(newton[pos])
                        smallest = SmallestShare(
                            link=k,
                            element_id=_element_id(links[k]),
                            share=share,
                            slope=float(slopes[pos]),
                            flow=float(q[pos]),
                        )
                    if q_all.size:
                        k = int(np.argmax(np.abs(q_all)))
                        largest = LargestFlow(
                            link=k, element_id=_element_id(links[k]), flow=float(q_all[k])
                        )
                message = singular_message(
                    singular,
                    it,
                    resumed=initial_flows is not None,
                    smallest=smallest,
                    largest=largest,
                )
                break
            dh = solved
        else:
            dh = np.zeros(0)
        dq = -d_inv * (energy + a12 @ dh)
        if not (np.all(np.isfinite(dh)) and np.all(np.isfinite(dq))):
            message = SINGULAR
            break
        h_free += dh
        q += dq
        iterations = it + 1

    if not converged:
        message += disconnected  # the part left out has no steady state in these statuses
    heads[reaches_head] = full_heads(h_free, known)[reaches_head]
    assert q_prev is not None  # the loop runs at least once
    flows[:] = q_prev  # the iterate the residuals and heads above belong to
    ic = int(np.argmax(np.abs(continuity_all))) if free_nodes.size else None
    ie = int(np.argmax(np.abs(energy_all))) if solve_links.size else None
    jc = _largest_exceeding(continuity_all, continuity_tol)
    je = _largest_exceeding(energy_all, energy_tol)
    return GgaResult(
        heads=heads,
        flows=flows,
        iterations=iterations,
        converged=converged,
        max_continuity=float(abs(continuity_all[ic])) if ic is not None else 0.0,
        max_continuity_node=int(free_nodes[ic]) if ic is not None else None,
        max_energy=float(abs(energy_all[ie])) if ie is not None else 0.0,
        max_energy_link=int(solve_links[ie]) if ie is not None else None,
        message=message,
        isolated_nodes=isolated_nodes,
        isolated_links=isolated_links,
        starved_links=starved,
        floating_sections=floating_sections,
        disconnected_sections=disconnected_sections,
        continuity_exceeded_node=int(free_nodes[jc]) if jc is not None else None,
        energy_exceeded_link=int(solve_links[je]) if je is not None else None,
        nonfinite_laws=nonfinite,
        nonfinite_balances=balances,
        lost_weights=singular,
        smallest_share=smallest,
        largest_flow=largest,
        check_heads=check_heads,
        check_flows=check_flows,
        still_converging=still,
    )
