"""Check the pump group curves over the corpus (CLAUDE.md D21; pump-groups.md §9.1, §9.2).

    uv run python -m tests.differential.pump_group_check [--workers N] [--only PREFIX]
                                                         [--every K] [--out FILE]

**Groups.** For every corpus project (``corpus.items()``) with two or more pumps: the groups the
proposal's suggestion rules give (§4, ``suggested_groups``, this module's reading of them: the
pumps of one chain of two-port elements that face the same way, a group per direction with two
or more; and the pumps of the pieces that a pair of junction components (tees, wyes,
reservoirs, reference nodes) within three junction hops of a pump's chain cuts off from every
fixed head and assigned flow while touching both), then every pair of pumps, at most
``GROUP_CAP`` groups per project (the rest counted, not checked; a suggestion of more than
``MAX_GROUP_PUMPS`` pumps, the request's limit, is counted and left out).

**A second station finder** (``second_station``), written from the definition of proposal §3.1 by
plain reachability (breadth-first searches, and Hopcroft and Tarjan's blocks for ``_on_a_way``; no
max flow), not from ``services/pump_groups.py``, whose public API only is used here. Vertices are
the solver network's port nodes and tee or wye centres, every reservoir or reference node taken
whole as one vertex. Barriers are what a station's interior may not hold: fixed heads,
assigned-flow ports and the ports of pumps that are not members. For a pair {a, b} of vertices that
are not centres, a and b are removed and the parts holding the members' ends are taken; the pair is
a station when those parts hold no barrier and a and b each touch both the interior (the member
links and every link touching the parts) and the rest (a link outside it, or a fixed head or
assigned flow of its own). The station is the live valid pair (below) with the fewest interior
links, or the dead one with the fewest when no pair is live: a place whose rest reaches only a
plug's branch is not where a flow can leave the station, and a pair whose members lie on no simple
path between its two places (``_on_a_way``) passes its flow around them. Only vertices reachable
from the members' ends without crossing a barrier are candidates (a group whose candidate region
exceeds ``REGION_CAP`` vertices is skipped and counted), and only pairs that can separate the
members from every barrier are tried: one of the pair lies on a shortest path from the members to a
barrier, the other on a shortest path that avoids the first (or anywhere, when the first alone cuts
every such path); a group that reaches no barrier at all tries every pair of its region, up to
``FLOATING_CAP`` vertices. The rest at S and at D is classified: *dead* when one of them reaches
neither the other nor a barrier outside the interior, or when no member lies on a simple path
between S and D (no flow can pass through the members), else *live*; *loop* when the rest at S
reaches D outside the station.

**Station checks** (a violation names its letter):

- (s1) ``find_station`` accepts only groups the second finder finds a station for, and a refusal
  with a structural reason (``NO_SEPARATING_PORTS``, ``NO_WAY_THROUGH``, ``FIXED_HEAD_INSIDE``,
  ``DIFFERENT_BOUNDARIES``, ``ASSIGNED_FLOW_INSIDE``, ``OTHER_PUMP_INSIDE``) of a group with a live
  station that the definition accepts (its members all facing one way, no active PRV or PSV inside)
  is a violation; of a live station the definition refuses too (members facing each other, a PRV or
  PSV inside: only the reason differs) or of a dead one it is counted;
- (s2) S and D, as unordered vertices, are the second finder's pair (each node tuple one port
  node or every port of one boundary, its ``StationPort`` naming it);
- (s3) the same interior link set; ``interior_connection_ids`` the connections whose link is
  inside, in project order; ``interior_component_ids`` in component order, holding every
  component with a link inside and nothing without a link or port inside; members in component
  order; ``group_curve``'s station equal to ``find_station``'s;
- (s4) the arrangement by the definitions of §3.1 on the second finder's structure (with the
  member links removed the station falls into parts: parallel, two parts, S's and D's, each
  member joining them; series, two or more members and one way from S's part to D's passing
  every member and every part; mixed, anything else); no member only faces D → S (a member
  faces S → D when some simple way from S's part to D's passes it from suction to discharge;
  a member in a loop inside, its suction and discharge in one part, faces neither way);
  ``oriented`` is only reported against how many members face S → D (the API sets it for a
  station whose looped member faces no way, so it does not mean every member faces S → D).
  Where S's part is D's (a way between them passes no pump: a bypass inside; ``bypass``
  reported exactly there), the members are read along the bypass by the definition of D21 as of
  1.6.4 (loose ends B1, written from its design, final.md §1, not from the API): a way is a
  simple path from S to D through the station, members' links included, that enters and leaves
  each part at most once, and a member faces S → D when some way passes it from suction to
  discharge. The oracle (``bypass_ways``) enumerates those paths, at most ``BYPASS_WAY_CAP``
  per station (a station that reaches it is counted, not checked). The strict condition is
  computed apart (``separators``, each vertex of S's part removed in turn): an *excursion*
  leaves S's part through a member and returns through one, each member and each other part
  passed at most once (``excursions``), and it is undecided when both its ends lie strictly
  inside a bead (neither a separator nor in a piece hanging off one separator alone) on the
  same side of every separator. Where an excursion is undecided the station is reported
  unoriented (S by the duty's flow or the finder's order); elsewhere no member faces only
  D → S along the bypass (S is the pumps' suction side, the majority's), and the station is
  reported oriented exactly when some member faces only one way;
- (s5) a refusal of a station that exists by structure: ``MEMBERS_OPPOSED`` names every member
  facing only one way when as many face each way, ``MEMBER_REVERSED`` the fewer otherwise, and
  in neither orientation of the pair does every member avoid facing only the other way; through
  the parts or, where S's part is D's, along the bypass as (s4) reads it, and none is raised
  there where an excursion is undecided;
  ``PRESSURE_CONTROL_INSIDE`` names exactly the PRVs and PSVs inside that are neither failed
  open nor failed closed, and with those failed open ``find_station`` gives the second finder's
  station (or, when the refusal also named reversed members, refuses for those only);
- (s6) the elements a structural refusal names: ``FIXED_HEAD_INSIDE``, ``ASSIGNED_FLOW_INSIDE``
  and ``OTHER_PUMP_INSIDE`` each name elements of their kind (another pump: not a member), and
  with all of them lifted as barriers together the second finder finds a station, or, with
  several fixed heads named, with each of them lifted alone (a larger region is counted, not
  checked); the members ``DIFFERENT_BOUNDARIES`` names have chains of pipes and two-port
  elements, from their suctions or from their discharges, ending at two or more different
  boundaries; the one place
  ``NO_SEPARATING_PORTS`` names alone cuts the members off from every barrier;
  ``NO_WAY_THROUGH`` names the components of a pair of places whose members lie on no simple
  path between them (the second finder's station, dead, or another such pair); and a
  ``PRESSURE_CONTROL_INSIDE`` beside a reason that lifts barriers names active PRVs or PSVs
  inside a station the second finder gives with those barriers lifted, together or one alone.

**Curve checks**, for every station: ``group_curve(numPoints=NUM_POINTS)`` against the case's
own ``solve_project`` state (no system curves). Its station is ``find_station``'s, or, when no
member orients that one (neither the API nor this module's reading, through the parts or along
a bypass: ``oriented_here``), the same swapped (oriented by the duty's flow; counted). A case that
did not converge must give no duty, no check and no points; a converged one gives no duty only
when S or D is closed off (a port without a node result that an ``ISOLATED_SECTION`` flag
names), and then a message and nothing else. The checks read the station as the API reports it
(after (s2) and (s3) it is the second finder's):

- (d) the duty check: ``agrees`` as recomputed (each flow within 0.5 % or 1e-6 m³/s of the
  duty's), its flows those of the point marked ``isDuty``; disagreements (D13: another steady
  state at the duty's rise) are listed, and are a violation only when more than
  ``DUTY_DISAGREE_MAX`` of the converged stations disagree. A disagreement where the case's
  solve holds a member running (``held_in_solve``, CLAUDE.md D9 as of 1.6.5: a fixed-speed
  member at forward flow whose head lies above its shutoff head s²H₀(0) + Htol and within its
  curve's highest point s²H₀,max + Htol, which only a hold reports) and the station alone at
  the duty's rise has that member closed (the point marked ``isDuty``) is counted apart
  (``duty_disagrees_held``), listed with the member's numbers, and left out of the fraction,
  both its count and its converged station: the whole network has no EPANET-consistent state
  for that member, the station alone at that rise has the closed one, so the two are different
  steady states by construction (D13), as ``unit_parallel_50647`` shows. Every other
  disagreement counts as before;
- (e) the duty against /solve: every member's status, speed, flow and head as ``pumpResults``;
  EGL(S) and the rise EGL(D) − EGL(S) exactly from the node or boundary results, or, where /solve
  gives no EGL at S or D (a floating section, UNDETERMINED_PRESSURE), the rise within
  ``ROUTE_TOL`` of the reported losses and running members' heads along a walk from S to D (no
  such walk: the rise is not determined, a violation); the station's flow the net flow from S
  into the interior read from the link, valve, relief valve, equipment, orifice, pump and branch
  results (within one node's continuity tolerance: a branch's port flows are read from its
  pipes), equal to the flow out at D within the solver's continuity tolerance summed over the
  interior's nodes;
- (f) the identities of §2.4 and §3.2: in parallel, the station's flow is the sum of the running
  members' flows (within that tolerance), each share flow / the station's flow (none only where
  the station's flow is within that tolerance of zero), and each running member's
  ``routeHeadLoss`` is head − rise and equals, within ``ROUTE_TOL`` (1e-9 m), the sum of the
  reported head losses (``linkResults``, ``valveResults``, ``reliefValveResults``,
  ``equipmentResults``, ``orificeResults``, ``branchResults[].pathHeadLosses``) along this
  module's own walk from S to its suction and from its discharge to D through the interior
  without the members; in series, every running member carries the station's flow, and with
  every member running each share is head / the sum of heads and ``interstageHeadLoss`` is
  that sum less the rise and equals the reported losses along the walk from S through every
  member to D (else no shares or interstage loss); a mixed station has no shares, route or
  interstage losses;
- (g) every converged point has a flow and its members in member order; in parallel the flow is the
  sum of the running members' flows, in series each running member's flow is the point's, within the
  continuity tolerance summed over the interior's nodes; a member that is not running has no flow; a
  running member that is not regulating (a fixed-speed pump, or a speed-controlled one at a limit)
  has a head at most its shutoff head s²H₀(0) + Htol at its speed (EPANET 2.2 pumpstatus), but for
  CLAUDE.md D9's exception as of 1.6.5: a fixed-speed member at forward flow (Q >= −Qtol) with no
  EPANET-consistent state is held running above it, up to its curve's highest point s²H₀,max + Htol
  at its speed (``PumpCurveModel.highest_point``; ``_held_member``). A head above that point, a
  speed-controlled member (never held) or a reverse flow stays a violation; every member held is
  counted (``held_above_shutoff``) and listed with its numbers. Where its head closed is the rise at
  any rise (``closed_head_is_rise``: its suction reaches S, and its discharge D, through pipes and
  ideal-junction legs that carry its flow alone, ending at S or D or at an ideal junction one of
  whose ports S or D is: closed, they carry no flow and lose no head, and the junction stays at S's
  or D's level, so closing it moves no other element's head or flow), the condition is decided here
  without a solve: a rise within s²H₀(0) (to ``ROUTE_TOL``) re-opens it closed, so it has no
  consistent state and the hold is verified (counted); a rise above it keeps it closed with every
  other element's status as solved, a consistent state, so the hold is a violation. Elsewhere (a
  header or a Crane tee on its way, a series or mixed station) the hold is counted as not verified,
  not a violation. A parallel member with flow at a rise above its shutoff head (its own head below
  the rise: a negative loss on its way, a Crane converging tee) is counted and listed; a point that
  did not converge has no flow and a reason;
- (h) the grid: the head range's minimum min(0, the rise), its maximum the larger of the rise
  and the largest sum, over the ways from S's part to D's, of the shutoff heads of the members
  the way passes forward and of those whose two ends lie in a part it passes (a bypass beside
  them), each that is on (a speed-controlled one's at its maximum speed), or, when no member
  faces only one way (S and D joined inside), every on member's shutoff head added up; the
  points those rises evenly spaced (to 1e-9 of the span), in rise order, with the duty's rise
  among them exactly once, marked ``isDuty``, its head the duty's exactly.

**Group system curve checks** (slice 4b, proposal §3.4 and §9.2; curve 'system', which an
active PRV or PSV inside does not refuse):

- (t1) every group: ``find_station(pressure_controls=False)`` is ``find_station``'s station when
  that accepts the group; refuses it with exactly the same issues less the
  ``PRESSURE_CONTROL_INSIDE`` ones when those are not all; and, when they are all, accepts it
  with the second finder's station (s2)-(s4). For every station so accepted,
  ``group_system_curve(numPoints=SYSTEM_POINTS)`` on its default range: its station
  ``find_station``'s (or the same swapped, when no member orients it), its duty, ``converged``
  and ``message`` ``group_curve``'s exactly, no group-curve fields; without a duty no points,
  check or range; with one, ``flowRange`` [the lower of 0 and Q_st, the default flowMax
  recomputed here: 1.2 × the largest of Q_st and ``group_curve``'s point flows at the same
  ``numPoints`` (Q_st alone with an active PRV or PSV inside), or, where none exceeds 1e-6
  m³/s, 1.2 × the sum of each member's
  curve's last data flow × its speed (``pump_library``)]; the points in increasing flow, the
  ``numPoints`` flows of ``numpy.linspace`` over the range and Q_st, exactly one point marked
  ``isDuty`` at Q_st when Q_st lies in the range (none when it does not, counted; where the
  system duty check then has no rise, the same station's group system curve is requested again
  on a range reaching Q_st, and its point marked ``isDuty``, its duty this one, is the duty's
  point for the check below, counted apart: the API solves that point whatever the range,
  ``duty_point``), standing for the grid flow it equals; ``reason`` null, ``converged`` true
  and ``message`` '' exactly when a point has a rise (and then every reason field empty), one
  of D10's nine codes otherwise; no message in a pump's words ('the pump', 'suction',
  'discharge', 'head across'); the system duty check's rise the duty point's and ``agrees`` as
  recomputed (|H_sys(Q_st) − ΔH_st| <= max(0.5 % of |ΔH_st|, 0.01 m); or, where the duty's
  point has no rise because a control valve sits at its switch, ``valve_at_switch`` with a
  finite ``openHead`` and a bound, ΔH_st on the bound's side of ``openHead`` within the same
  allowance: the curve's vertical part, open-defects-2.md §3 C2, counted apart). A
  disagreement is explained, counted and listed when
  the duty's flow has no rise (its point's reason; a rise on the other side of a vertical part
  counted apart), or when the check says the rest has more than one
  steady state there (D13) and either the station passes no flow (|Q_st| <= 1e-6 m³/s: a side
  the interior held closed can hang on elements that are closed or open at zero flow) or a
  control outside it, regulating in the case's solve, carries its whole flow (``at_switch``: a
  PRV, PSV or FCV active, or a speed-controlled pump holding its setpoint, in series, so that at
  Q_st it sits at its switch, D10's valve_at_switch, and every rise beyond the open valve's is a
  steady state too), or where the check says that the duty's point keeps its rise with a control
  valve open at its switch and that the solve's rise is another steady state beyond it
  (``kept_switch``: the move engine refused that valve's vertical, solver-limits.md §6.1 B2-5;
  confirmed here when the valve is a PRV, PSV or FCV outside the station that the case's solve
  has active, so that it is throttled at the duty's rise, which lies on the side the words say);
  any other is a violation. The largest |H_sys(Q_st) − ΔH_st| of the checks
  that agree is reported, and the largest |ΔH_st − openHead| of those on a vertical part.
- (t2) invariance, every station with a duty: the same group's system curve on the same flows
  (the base's ``flowMin`` and ``flowMax``) after (a) every member's status set to 'off' and (b)
  every member's speed changed (0.8 ×, or halfway to its minimum speed), each grid point equal
  to the base's in every field (rise bit for bit, reason, ids, numbers, message), skipping grid
  flows where either curve's duty stands (another start); an edit the model or the topology
  refuses, an edited case with no duty, or a station oriented the other way by its duty's flow
  is skipped and counted (only a station this module does not read: one it reads, through the
  parts or along a bypass, oriented the other way is a violation).
- (t3) every corpus pump p alone: ``find_station`` gives exactly the station between its own
  suction and discharge (parallel, the pump's link alone inside), or refuses it as the
  definition allows (s1)-(s6); ``group_system_curve(project, [p], 0, default_flow_max(built,
  p), ONE_POINTS)`` passes (t1)'s point checks, and at every grid flow equals /system-curve's
  point (``system_curve`` with the same flows) bit for bit in rise, ``converged``, reason and
  every reason field, and in its message once the pump's words are put in the station's ('the
  pump' -> 'the station', 'suction' -> 'inlet', 'discharge' -> 'outlet', 'the head across' ->
  'the rise across': a valve's own inlet and outlet are never mapped, since only the pump's
  message is rewritten); for ``not_converged`` the outer loop names the forced element itself,
  'station p' for 'p', and lists it last among the controls whose pressure is undetermined,
  so those two are normalised too. The grid flow the duty stands for is the duty's solve, warm
  from the case's, not /system-curve's: it is compared within D6 and counted (equal, within D6,
  another state), not a violation. A pump with no duty (the case not converged, S or D closed
  off or floating) has no points to compare, counted by cause.
- (t4) the time of each group system curve, of each invariance curve, of each one-member curve
  and of its pump's own /system-curve (median and largest); a curve over the request's 45 s
  budget (``BUDGET``) is a violation.

The report counts groups by source (suggested, pair) and outcome, stations by arrangement (and
``oriented`` against the members facing S → D), the stations whose S's part is D's by how they
read along the bypass (``bypass_outcome``, without the PRV/PSV rule), refusals by reason,
refusals whose reason differs from the definition's, dead-end and skipped groups, cases not
converged, duty-check disagreements (those where the solve holds a member apart), the members
held running above their shutoff heads (verified or not), the largest |difference| /
allowance of every toleranced identity, and the times of ``find_station``, the second finder
and ``group_curve`` (median and largest); then the group system curves (stations by
arrangement, curves with and without a duty, points by reason, the default range's rule, the
system duty checks and their explained disagreements), invariance, the one-member stations
(pumps by outcome, points by reason, messages compared, the duty's grid flow) and the timings
(t4).
Exit status 1 on any violation. ``--every K`` checks every K-th project of the selection (a
sample, stated in the report). ``test_pump_group_check_smoke.py`` runs the reference cases, the
unit-test networks, the ladders and a few fuzz seeds, and falsified results.
"""

import argparse
import dataclasses
import functools
import itertools
import json
import math
import re
import statistics
import sys
import time
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from multiprocessing import Pool
from typing import Any

import numpy as np
from pydantic import ValidationError

from opensolve_pipe.models.components import (
    AssignedFlow,
    CheckValve,
    ControlValve,
    Equipment,
    IdealReferenceNode,
    IsolationValve,
    Orifice,
    Pump,
    ReliefValve,
    Reservoir,
    TeeBranch,
    WyeBranch,
)
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.pump_groups import (
    GroupMemberPoint,
    PumpGroupDuty,
    PumpGroupDutyMember,
    PumpGroupSystemPoint,
    StationPort,
)
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import (
    GroupCurve,
    NotAStationError,
    Station,
    find_station,
    group_curve,
    group_system_curve,
    system_network,
)
from opensolve_pipe.services.solver import TopologyError, solve_project
from opensolve_pipe.services.solver import system_curve as pump_system_curve
from opensolve_pipe.services.solver.builder import BuiltNetwork, PumpData, build_network
from opensolve_pipe.services.solver.gga import CONTINUITY_ATOL, CONTINUITY_RTOL
from opensolve_pipe.services.solver.network import LinkKind
from opensolve_pipe.services.solver.status import HTOL, QTOL, run_outer_loop
from opensolve_pipe.services.solver.system_curve import SystemCurve, default_flow_max
from tests.differential.corpus import Item, items, load

GROUP_CAP = 30
"""Groups checked per project at most (suggestions first, then pairs); the rest are counted."""
MAX_GROUP_PUMPS = 6
"""Members of a group at most (the request's limit); larger suggestions are counted, not run."""
REGION_CAP = 400
"""Vertices of the candidate region above which the second finder skips a group (counted)."""
FLOATING_CAP = 150
"""Vertices of a region that reaches no barrier above which its every pair is not tried."""
NUM_POINTS = 9
"""Rises of each group curve (``numPoints``), to keep the run short."""
ROUTE_TOL = 1.0e-9
"""m: a route or interstage loss against the reported losses summed along the walk (§9.1)."""
EXACT_RTOL = 1.0e-12
"""Relative slack for values that are the same numbers combined in another order."""
DUTY_RTOL = 0.005
"""The duty check's relative tolerance (D6's 0.5 %)."""
DUTY_FLOOR = 1.0e-6
"""m³/s: the duty check's flow floor (D16's)."""
DUTY_DISAGREE_MAX = 0.02
"""The largest fraction of converged stations whose duty check may disagree (D13: another
steady state at the duty's rise) before the disagreements are a violation."""
STRUCTURAL = frozenset(
    {
        "NO_SEPARATING_PORTS",
        "NO_WAY_THROUGH",
        "FIXED_HEAD_INSIDE",
        "DIFFERENT_BOUNDARIES",
        "ASSIGNED_FLOW_INSIDE",
        "OTHER_PUMP_INSIDE",
    }
)
"""Refusal reasons that mean no station by structure; MEMBER_REVERSED, MEMBERS_OPPOSED and
PRESSURE_CONTROL_INSIDE refuse a station that exists."""
REVERSAL = frozenset({"MEMBER_REVERSED", "MEMBERS_OPPOSED"})
"""Members facing D -> S: a minority against the rest, or as many each way (a tie)."""
SYSTEM_POINTS = 9
"""Flows of each group system curve (``numPoints``, curve 'system'; t1, t2), as the group
curve's rises."""
ONE_POINTS = 11
"""Flows of each one-member station's system curve and of its pump's own (t3), the fuzz
corpus's /system-curve count."""
HEAD_FLOOR = 0.01
"""m: D6's head floor (the system duty check's)."""
RANGE_FACTOR = 1.2
"""The default flowMax: this factor × the largest of the duty's and the group curve's flows."""
RANGE_FLOOR = 1.0e-6
"""m³/s: below this the default flowMax falls back on the members' curves (no flow through the
station at the duty or on the group curve)."""
NOTES_SHOWN = 60
"""Notes on pumps alone (t3) printed in the report; every one is in the --out records."""
BUDGET = 45.0
"""s: the request budget (CLAUDE.md D10) a curve's computation is held against (t4)."""
SYSTEM_REASONS = frozenset(
    {
        "no_way_through",
        "beyond_limit",
        "below_floor",
        "no_steady_state_found",
        "free_level",
        "closed_off",
        "valve_at_switch",
        "not_converged",
        "not_computed",
    }
)
"""D10's reasons a system-curve point has no head (rise)."""
PUMP_WORDS = re.compile(r"\bthe pump\b|\bsuction\b|\bdischarge\b|\bhead across\b")
"""A pump's words for the forced element, which a station's messages must not use."""
D13_WORDS = ("another steady state", "more than one steady state")
"""D13's words: each of the two messages of a system duty check whose rise disagrees holds one
(pumps-results-layout.md §9 A1). D10's reason words ("no steady state carries this flow ...",
"no steady state found ...") are not them, so the message of no rise beside a rise explains
nothing."""
REASON_FIELDS = (
    "component_ids",
    "assigned_flow_node_ids",
    "limit_flow",
    "passed_flow",
    "open_head",
    "open_head_bound",
    "starts_tried",
)
"""A system-curve point's reason fields beside its code (D10), empty on a point with a rise."""
PROFILES = ("ref", "unit", "ladder", "wye", "fuzz", "fuzzfc", "fuzzaf")
TWO_PORT = (Pump, IsolationValve, CheckValve, ControlValve, ReliefValve, Equipment, Orifice)
"""Components with two ports and one link between them, first port in (chains, §4)."""
JUNCTION = (TeeBranch, WyeBranch, Reservoir, IdealReferenceNode)
"""Components where chains meet (§4: tees and wyes, and a reservoir pumps draw from)."""


def profile(name: str) -> str:
    return name.split("_", 1)[0]


# --------------------------------------------------------------------------- the graph


@dataclass(frozen=True)
class Graph:
    """The solver network with every reservoir and reference node joined into one vertex."""

    vertex: tuple[int, ...]
    """Node index -> vertex."""
    nodes: tuple[tuple[int, ...], ...]
    """Vertex -> its node indices."""
    label: tuple[str, ...]
    """Vertex -> 'componentId:portId', 'componentId:#center', or 'componentId' (a boundary)."""
    component: tuple[str, ...]
    """Vertex -> its component id."""
    port: tuple[str | None, ...]
    """Vertex -> its port id; None for a boundary taken whole or a centre."""
    boundary: frozenset[int]
    """Reservoir and reference-node vertices (fixed heads)."""
    assigned: frozenset[int]
    """Assigned-flow port vertices."""
    centre: frozenset[int]
    """Tee and wye centres (never S or D)."""
    pump_ends: dict[str, tuple[int, int]]
    """Pump id -> (suction vertex, discharge vertex)."""
    pump_link: dict[str, int]
    """Pump id -> its link."""
    ends: tuple[tuple[int, int], ...]
    """Link index -> (start vertex, end vertex)."""
    adjacent: tuple[tuple[tuple[int, int], ...], ...]
    """Vertex -> ((neighbour vertex, link index), ...)."""


def graph_of(built: BuiltNetwork) -> Graph:
    net = built.network
    vertex: list[int] = []
    key_of: dict[str, int] = {}
    labels: list[str] = []
    comps: list[str] = []
    ports: list[str | None] = []
    members: list[list[int]] = []
    boundary: set[int] = set()
    assigned: set[int] = set()
    centre: set[int] = set()
    for node in net.nodes:
        comp = built.components[node.component_id]
        whole = isinstance(comp, Reservoir | IdealReferenceNode)
        key = comp.id if whole else node.key
        if key not in key_of:
            key_of[key] = len(labels)
            labels.append(key)
            comps.append(comp.id)
            ports.append(None if whole else node.port_id)
            members.append([])
        v = key_of[key]
        vertex.append(v)
        members[v].append(node.index)
        if whole:
            boundary.add(v)
        elif isinstance(comp, AssignedFlow):
            assigned.add(v)
        elif node.port_id is None:
            centre.add(v)
    ends = tuple((vertex[link.start], vertex[link.end]) for link in net.links)
    adjacent: list[list[tuple[int, int]]] = [[] for _ in labels]
    for index, (u, v) in enumerate(ends):
        adjacent[u].append((v, index))
        if v != u:
            adjacent[v].append((u, index))
    index_of = net.node_index
    return Graph(
        vertex=tuple(vertex),
        nodes=tuple(tuple(m) for m in members),
        label=tuple(labels),
        component=tuple(comps),
        port=tuple(ports),
        boundary=frozenset(boundary),
        assigned=frozenset(assigned),
        centre=frozenset(centre),
        pump_ends={
            pid: (vertex[index_of[data.suction]], vertex[index_of[data.discharge]])
            for pid, data in built.pumps.items()
        },
        pump_link={pid: data.link_index for pid, data in built.pumps.items()},
        ends=ends,
        adjacent=tuple(tuple(a) for a in adjacent),
    )


def anchors(graph: Graph, members: Iterable[str]) -> set[int]:
    """Fixed heads, assigned flows and the ports of pumps that are not members: what a station's
    interior may not hold (its barriers), and where flow can enter or leave the rest."""
    inside = set(members)
    out = set(graph.boundary) | set(graph.assigned)
    for pid, (s, d) in graph.pump_ends.items():
        if pid not in inside:
            out.update((s, d))
    return out


# --------------------------------------------------------------------------- second finder


@dataclass(frozen=True)
class Found:
    """A station by the definition (``second_station``)."""

    pair: frozenset[int]
    """S and D (vertices), unordered."""
    inside: frozenset[int]
    """The interior vertices (neither S nor D)."""
    links: frozenset[int]
    """The interior links."""
    live: bool
    """The rest at S and at D each reach the other or a barrier outside the interior."""
    loop: bool
    """The rest at S reaches D outside the station."""
    alternatives: tuple[tuple[frozenset[int], frozenset[int]], ...] = ()
    """(pair, links) of every other valid pair with as few interior links (none: unique)."""


@dataclass(frozen=True)
class Skipped:
    region: int
    """The candidate region's size (above the cap)."""


def _reach(graph: Graph, starts: Iterable[int], barriers: set[int]) -> set[int]:
    """Vertices reachable from ``starts`` without crossing a barrier (barriers reached)."""
    seen = set(starts)
    queue = deque(seen)
    while queue:
        u = queue.popleft()
        if u in barriers:
            continue
        for v, _ in graph.adjacent[u]:
            if v not in seen:
                seen.add(v)
                queue.append(v)
    return seen


def _path_to_barrier(
    graph: Graph, starts: Iterable[int], barriers: set[int], avoid: int | None = None
) -> list[int]:
    """The vertices of a shortest path from ``starts`` to a barrier that never enters
    ``avoid`` and crosses no barrier (it ends at the first), or [] when there is none."""
    previous: dict[int, int | None] = {s: None for s in starts if s != avoid}
    queue = deque(previous)
    while queue:
        u = queue.popleft()
        if u in barriers:
            path = [u]
            while (p := previous[path[-1]]) is not None:
                path.append(p)
            return path
        for v, _ in graph.adjacent[u]:
            if v not in previous and v != avoid:
                previous[v] = u
                queue.append(v)
    return []


def _pairs(
    graph: Graph, starts: set[int], barriers: set[int], region: set[int]
) -> list[frozenset[int]] | Skipped:
    """The pairs that can separate the members from every barrier (module docstring)."""
    candidates = sorted(v for v in region if v not in graph.centre)
    first = _path_to_barrier(graph, starts, barriers)
    if not first:
        if len(region) > FLOATING_CAP:
            return Skipped(len(region))
        return [frozenset(p) for p in itertools.combinations(candidates, 2)]
    out: set[frozenset[int]] = set()
    for a in first:
        if a in graph.centre:
            continue
        second = _path_to_barrier(graph, starts, barriers, avoid=a)
        partners = second if second else candidates
        out.update(frozenset((a, b)) for b in partners if b != a and b not in graph.centre)
    return sorted(out, key=sorted)


def _evaluate(
    graph: Graph,
    pair: frozenset[int],
    starts: set[int],
    member_links: frozenset[int],
    barriers: set[int],
) -> tuple[frozenset[int], frozenset[int]] | None:
    """(inside, interior links) when ``pair`` is a station by the definition, else None."""
    seen = {s for s in starts if s not in pair}
    queue = deque(seen)
    while queue:
        u = queue.popleft()
        if u in barriers:
            return None
        for v, _ in graph.adjacent[u]:
            if v not in seen and v not in pair:
                seen.add(v)
                queue.append(v)
    links = set(member_links)
    for u in seen:
        links.update(link for _, link in graph.adjacent[u])
    frozen = frozenset(links)
    for v in pair:
        touches = [link in frozen for _, link in graph.adjacent[v]]
        own_rest = v in graph.boundary or v in graph.assigned
        if not any(touches) or (all(touches) and not own_rest):
            return None
    return frozenset(seen), frozen


def _on_a_way(graph: Graph, a: int, b: int, links: frozenset[int], members: frozenset[int]) -> bool:
    """Whether a member link lies on some simple path from ``a`` to ``b`` through the interior
    ``links``: an edge lies on one exactly when it shares a biconnected component with a virtual
    edge a-b (Hopcroft and Tarjan's blocks, found here by depth-first search with an edge
    stack). A station whose members lie on no such path passes its flow around them."""
    virtual = -1
    adj: dict[int, list[tuple[int, int]]] = {}
    edges = [(u, v, link) for u in range(len(graph.adjacent)) for v, link in graph.adjacent[u]]
    seen_links: set[int] = set()
    for u, v, link in [*edges, (a, b, virtual)]:
        if (link in seen_links) or u == v or (link != virtual and link not in links):
            continue
        seen_links.add(link)
        adj.setdefault(u, []).append((v, link))
        adj.setdefault(v, []).append((u, link))
    disc: dict[int, int] = {}
    low: dict[int, int] = {}
    stack: list[int] = []
    found: set[int] = set()

    def dfs(u: int, parent: int | None) -> None:
        disc[u] = low[u] = len(disc)
        for v, link in adj.get(u, []):
            if link == parent:
                continue
            if v not in disc:
                stack.append(link)
                dfs(v, link)
                low[u] = min(low[u], low[v])
                if low[v] >= disc[u]:
                    block: set[int] = set()
                    while True:
                        x = stack.pop()
                        block.add(x)
                        if x == link:
                            break
                    if virtual in block:
                        found.update(block)
            elif disc[v] < disc[u]:
                stack.append(link)
                low[u] = min(low[u], disc[v])

    dfs(a, None)
    return bool(found & members)


def _rest_reaches(
    graph: Graph, start: int, other: int, links: frozenset[int], targets: set[int]
) -> str:
    """'anchor' when the rest at ``start`` (links outside ``links``) reaches a vertex of
    ``targets`` before ``other``, 'other' when it reaches ``other`` only, else 'dead'."""
    if start in targets:
        return "anchor"
    seen = {start}
    queue = deque([start])
    met_other = False
    while queue:
        u = queue.popleft()
        for v, link in graph.adjacent[u]:
            if link in links or v in seen:
                continue
            seen.add(v)
            if v in targets:
                return "anchor"
            if v == other:
                met_other = True
                continue
            queue.append(v)
    return "other" if met_other else "dead"


def second_station(
    graph: Graph, members: Sequence[str], lifted: Iterable[int] = ()
) -> Found | Skipped | None:
    """The station holding ``members`` by the definition (module docstring), None when there is
    none, ``Skipped`` when the candidate region is too large. ``lifted``: vertices that are not
    barriers here (s6)."""
    starts = {v for m in members for v in graph.pump_ends[m]}
    targets = anchors(graph, members)
    barriers = targets - set(lifted)
    region = _reach(graph, starts, barriers)
    if len(region) > REGION_CAP:
        return Skipped(len(region))
    pairs = _pairs(graph, starts, barriers, region)
    if isinstance(pairs, Skipped):
        return pairs
    member_links = frozenset(graph.pump_link[m] for m in members)
    valid: list[tuple[int, frozenset[int], frozenset[int], frozenset[int]]] = []
    for pair in pairs:
        result = _evaluate(graph, pair, starts, member_links, barriers)
        if result is not None:
            valid.append((len(result[1]), pair, *result))
    if not valid:
        return None
    valid.sort(key=lambda t: (t[0], sorted(t[1])))

    def rests(pair: frozenset[int], links: frozenset[int]) -> tuple[str, str]:
        a, b = sorted(pair)
        at_a = _rest_reaches(graph, a, b, links, barriers)
        return at_a, _rest_reaches(graph, b, a, links, barriers)

    # A place whose rest reaches neither the other place nor a barrier (a plug's branch) is no
    # place a flow passes, and members on no simple path between the two places are a dead end
    # inside (the flow passes around them): the station is the smallest *live* pair; the
    # smallest dead one only when no pair is live (then no flow passes through the members, and
    # the API refuses the group).
    def is_live(pair: frozenset[int], links: frozenset[int]) -> bool:
        a, b = sorted(pair)
        return "dead" not in rests(pair, links) and _on_a_way(graph, a, b, links, member_links)

    tank = _through_one_boundary(graph, starts, barriers, valid)
    if tank is not None:
        # The members' side loops through one tank, which can be a place taken whole: the pairs
        # holding it, and the smallest pair that cuts the members off from it (the station the
        # loop would give without it), are ranked by how they read as a station (``_tank_tier``)
        # before their size, since a tank taken whole also gives pairs whose members circulate
        # through the tank itself.
        def rank(v: tuple[int, frozenset[int], frozenset[int], frozenset[int]]) -> tuple[int, int]:
            size, pair, inside, links = v
            if "dead" in rests(pair, links):  # a place whose rest leads nowhere: a dead end
                return 4, size
            return _tank_tier(graph, members, pair, inside, links, member_links), size

        avoiding = [v for v in valid if tank not in v[1]][:1]  # valid is in size order
        # with the tank taken whole, a member on no way or none telling the places apart means a
        # member circulating through the tank itself: not a station
        holding = [v for v in valid if tank in v[1] and rank(v)[0] not in (1, 2)]
        ranked = sorted(avoiding + holding, key=lambda v: (rank(v), sorted(v[1])))
        if not ranked:
            return None
        best = rank(ranked[0])
        size, pair, inside, links = ranked[0]
        alternatives = tuple((v[1], v[3]) for v in ranked[1:] if rank(v) == best)
    else:
        live = [v for v in valid if is_live(v[1], v[3])]
        chosen = live or valid
        size, pair, inside, links = chosen[0]
        alternatives = tuple((p, lk) for n, p, _, lk in chosen[1:] if n == size)
    a, b = sorted(pair)
    at_a, at_b = rests(pair, links)
    return Found(
        pair=pair,
        inside=inside,
        links=links,
        live=is_live(pair, links),
        loop=at_a == "other" or at_b == "other" or _loops(graph, a, b, links),
        alternatives=alternatives,
    )


def _through_one_boundary(
    graph: Graph,
    starts: set[int],
    barriers: set[int],
    valid: list[tuple[int, frozenset[int], frozenset[int], frozenset[int]]],
) -> int | None:
    """The reservoir or reference node c that alone, and no other vertex alone (tee and wye
    centres aside), cuts the members' ends off from every barrier, when some valid pair holds
    it (the members' side closes a loop through that tank), else None."""

    def cuts(v: int) -> bool:
        seen = {u for u in starts if u != v}
        queue = deque(seen)
        while queue:
            u = queue.popleft()
            if u in barriers:
                return False
            for w, _ in graph.adjacent[u]:
                if w != v and w not in seen:
                    seen.add(w)
                    queue.append(w)
        return True

    region = _reach(graph, starts, barriers)
    tanks = [c for c in sorted(barriers & graph.boundary) if c in region and cuts(c)]
    if len(tanks) != 1 or not any(tanks[0] in pair for _, pair, _, _ in valid):
        return None
    if any(cuts(v) for v in region - barriers - graph.centre):
        return None
    return tanks[0]


def _tank_tier(
    graph: Graph,
    members: Sequence[str],
    pair: frozenset[int],
    inside: frozenset[int],
    links: frozenset[int],
    member_links: frozenset[int],
) -> int:
    """How a pair with a tank taken whole reads as a station, best first: 0 every member faces
    from one place to the other; 1 none faces only one way, but one lies on a simple path
    between them; 2 the members that face only one way all face the same way, some member on no
    way (circulating inside); 3 members face only one way in both directions; 4 no member on a
    simple path between the places."""
    a, b = sorted(pair)
    st = structure(graph, View(s=a, d=b, inside=inside, links=links), members)
    to_b, to_a = only_against(st, b, a), only_against(st, a, b)
    if not to_a and not to_b:
        return 1 if _on_a_way(graph, a, b, links, member_links) else 4
    if to_a and to_b:
        return 3
    return 0 if (to_a or to_b) == set(members) else 2


def _loops(graph: Graph, a: int, b: int, links: frozenset[int]) -> bool:
    """The rest at ``a`` reaches ``b`` outside the station (through anchors too)."""
    seen = {a}
    queue = deque([a])
    while queue:
        u = queue.popleft()
        for v, link in graph.adjacent[u]:
            if link in links or v in seen:
                continue
            if v == b:
                return True
            seen.add(v)
            queue.append(v)
    return False


# --------------------------------------------------------------------------- structure


@dataclass(frozen=True)
class View:
    """A station as the checks read it: S and D oriented as the API reports them."""

    s: int
    d: int
    inside: frozenset[int]
    links: frozenset[int]


@dataclass(frozen=True)
class Structure:
    """The station with its member links removed: parts, and the members joining them."""

    part: dict[int, int]
    """Station vertex -> part representative."""
    edges: tuple[tuple[str, int, int], ...]
    """(member, part of its suction, part of its discharge), in member order."""


def structure(graph: Graph, view: View, members: Sequence[str]) -> Structure:
    member_links = {graph.pump_link[m] for m in members}
    parent = {v: v for v in view.inside | {view.s, view.d}}

    def find(v: int) -> int:
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for link in view.links:
        if link in member_links:
            continue
        u, v = graph.ends[link]
        if u in parent and v in parent:
            parent[find(u)] = find(v)
    edges = tuple((m, find(graph.pump_ends[m][0]), find(graph.pump_ends[m][1])) for m in members)
    return Structure(part={v: find(v) for v in parent}, edges=edges)


def ways(st: Structure, start: int, end: int) -> list[list[tuple[str, bool]]]:
    """Every simple way from vertex ``start``'s part to ``end``'s through the members: the
    members passed in turn, each with whether it is passed from suction to discharge."""
    out: list[list[tuple[str, bool]]] = []
    first, last = st.part[start], st.part[end]
    if first == last:
        return [[]]

    def walk(at: int, visited: set[int], used: list[tuple[str, bool]]) -> None:
        if at == last:
            out.append(list(used))
            return
        for m, p, q in st.edges:
            if p == q or any(m == u for u, _ in used):
                continue
            for here, there, forward in ((p, q, True), (q, p, False)):
                if here == at and there not in visited:
                    used.append((m, forward))
                    visited.add(there)
                    walk(there, visited, used)
                    visited.discard(there)
                    used.pop()

    walk(first, {first}, [])
    return out


def facing(st: Structure, start: int, end: int) -> set[str]:
    """Members that some way from ``start`` to ``end`` passes from suction to discharge."""
    return {m for way in ways(st, start, end) for m, forward in way if forward}


def only_against(st: Structure, start: int, end: int) -> set[str]:
    """Members that face ``end`` -> ``start`` and not ``start`` -> ``end``."""
    return facing(st, end, start) - facing(st, start, end)


def arrangement(st: Structure, s: int, d: int) -> str:
    """parallel, series or mixed by the definitions of §3.1 (module docstring, s4)."""
    ps, pd = st.part[s], st.part[d]
    parts = set(st.part.values())
    if ps != pd and parts == {ps, pd} and all({p, q} == {ps, pd} for _, p, q in st.edges):
        return "parallel"
    n = len(st.edges)
    if n >= 2 and ps != pd and len(parts) == n + 1 and any(len(w) == n for w in ways(st, s, d)):
        return "series"
    return "mixed"


# --------------------------------------------------------------------------- along a bypass


BYPASS_WAY_CAP = 10_000
"""Ways from S to D the bypass oracle (``bypass_ways``) enumerates per station at most; a
station that reaches it (or ``BYPASS_STEP_CAP`` steps) is counted, and its members' directions
are not checked."""
BYPASS_STEP_CAP = 2_000_000
"""Steps of the oracle's depth-first search per station at most (counted with the ways' cap)."""

Excursion = tuple[int, int, tuple[tuple[str, bool], ...]]
"""(x, y, the members passed in turn, each with whether from suction to discharge): a walk that
leaves S's part at x through a member and returns to it at y through a member."""


@dataclass(frozen=True)
class BypassReading:
    """A station whose S's part is D's (a way between them passes no pump: a bypass inside),
    read from ``View.s`` to ``View.d`` by the definition (CLAUDE.md D21 as of 1.6.4, loose ends
    B1; module docstring, (s4))."""

    undecided: bool
    """Some excursion has both its ends strictly inside one bead of S's part (the strict
    condition): the members are not read, and the oracle is not run."""
    capped: bool
    """The oracle stopped at ``BYPASS_WAY_CAP`` ways or ``BYPASS_STEP_CAP`` steps."""
    forward: frozenset[str]
    """Members some way from s to d passes from suction to discharge."""
    backward: frozenset[str]
    """Members some way from s to d passes from discharge to suction."""
    ways: int
    """The ways the oracle enumerated."""

    @property
    def to_d(self) -> frozenset[str]:
        """Members that face only s -> d."""
        return self.forward - self.backward

    @property
    def to_s(self) -> frozenset[str]:
        """Members that face only d -> s."""
        return self.backward - self.forward

    @property
    def read(self) -> bool:
        """Whether the members' directions tell s from d: decided, complete, and some member
        read one way only."""
        return not self.undecided and not self.capped and bool(self.to_d or self.to_s)


def _piping(graph: Graph, view: View, st: Structure, members: Sequence[str]) -> dict[int, set[int]]:
    """S's part (which is D's) as a graph: its vertices and the station's links between them
    that are not members' (every link of a part is one: parts are components without them)."""
    member_links = {graph.pump_link[m] for m in members}
    p0 = st.part[view.s]
    adj: dict[int, set[int]] = {v: set() for v, p in st.part.items() if p == p0}
    for link in view.links:
        u, v = graph.ends[link]
        if link not in member_links and u != v and u in adj and v in adj:
            adj[u].add(v)
            adj[v].add(u)
    return adj


def _reach_in(adj: dict[int, set[int]], start: int, removed: int) -> set[int]:
    """What ``start`` reaches in ``adj`` without the vertex ``removed`` (nothing when it is)."""
    if start == removed:
        return set()
    seen = {start}
    queue = deque([start])
    while queue:
        u = queue.popleft()
        for w in adj[u]:
            if w != removed and w not in seen:
                seen.add(w)
                queue.append(w)
    return seen


def separators(adj: dict[int, set[int]], s: int, d: int) -> dict[int, tuple[set[int], set[int]]]:
    """The separators of S's part: s, d and every vertex whose removal leaves s and d in
    different pieces of it, each with (what s reaches, what d reaches) without it. Each vertex is
    removed in turn and searched from s (and, for a separator, from d): quadratic, and written
    from the definition (final.md §1.5), not from the API's linear sweep."""
    out: dict[int, tuple[set[int], set[int]]] = {}
    for c in sorted(adj):
        from_s = _reach_in(adj, s, c)
        if c in (s, d) or d not in from_s:
            out[c] = (from_s, _reach_in(adj, d, c))
    return out


def inside_a_bead(v: int, seps: dict[int, tuple[set[int], set[int]]]) -> tuple[bool, ...] | None:
    """v's sides, whether s reaches it without each separator in turn, when v lies strictly
    inside a bead: it is no separator, and no separator's removal leaves it in a piece with
    neither s nor d (a piece hanging off that separator alone). None otherwise."""
    if v in seps:
        return None
    sides: list[bool] = []
    for from_s, from_d in seps.values():
        if v in from_s:
            sides.append(True)
        elif v in from_d:
            sides.append(False)
        else:
            return None
    return tuple(sides)


def excursions(graph: Graph, st: Structure, members: Sequence[str], p0: int) -> list[Excursion]:
    """Every excursion from S's part ``p0`` (final.md §1.4): it leaves through a member and
    returns through a member, passing each member at most once and each other part at most once
    (so a member with both ends in one other part is never passed); a member with both ends in
    S's part is a one-member excursion, in each direction. The way inside each other part it
    passes always exists (a part is connected), so excursions are found on the parts alone."""
    out: list[Excursion] = []

    def walk(x: int, at: int, used: tuple[tuple[str, bool], ...], visited: set[int]) -> None:
        for m in members:
            if any(m == u for u, _ in used):
                continue
            suction, discharge = graph.pump_ends[m]
            for here, there, forward in ((suction, discharge, True), (discharge, suction, False)):
                if st.part[here] != at:
                    continue
                passed = (*used, (m, forward))
                first = x if used else here
                target = st.part[there]
                if target == p0:
                    out.append((first, there, passed))
                elif target not in visited:
                    walk(first, target, passed, visited | {target})

    walk(-1, p0, (), set())
    return out


def bypass_ways(
    graph: Graph, view: View, st: Structure, members: Sequence[str]
) -> tuple[set[str], set[str], int, bool]:
    """The oracle (exact's brute force, final.md §9 (iii)): every simple path from s to d
    through the station's links, the members' included, that enters and leaves each part at most
    once (S's part, which is D's, is left once and entered again once at most: passing a member
    leaves the part at one end and enters the part at the other), with each member's directions
    collected: (forward, backward, ways, capped). Once a way is back in S's part it may not leave
    again, so no member lies on the rest of it: whether some rest reaches d without the way's
    vertices is searched once, breadth first, instead of enumerating every rest; a way that
    reaches d without passing a member reads nothing and is counted only. Stops at
    ``BYPASS_WAY_CAP`` ways or ``BYPASS_STEP_CAP`` steps (capped)."""
    member_of = {graph.pump_link[m]: m for m in members}
    adj: dict[int, list[tuple[int, int]]] = {v: [] for v in st.part}
    for link in sorted(view.links):
        u, v = graph.ends[link]
        if u != v and u in adj and v in adj:
            adj[u].append((v, link))
            adj[v].append((u, link))
    piping = _piping(graph, view, st, members)
    s, d, p0 = view.s, view.d, st.part[view.s]
    forward: set[str] = set()
    backward: set[str] = set()
    ways = steps = 0
    capped = False
    visited = {s}
    entered: set[int] = set()
    left: set[int] = set()
    passed: list[tuple[str, bool]] = []

    def found() -> None:
        nonlocal ways, capped
        ways += 1
        for m, fwd in passed:
            (forward if fwd else backward).add(m)
        if ways >= BYPASS_WAY_CAP:
            capped = True

    def rest_reaches(u: int) -> bool:
        if u == d:
            return True
        seen = {u}
        queue = deque([u])
        while queue:
            x = queue.popleft()
            for w in piping[x]:
                if w == d:
                    return True
                if w not in seen and w not in visited:
                    seen.add(w)
                    queue.append(w)
        return False

    def reaches_d(u: int) -> bool:
        """d can still be reached from u without the way's vertices (a necessary condition)."""
        seen = {u}
        queue = deque([u])
        while queue:
            x = queue.popleft()
            for w, _ in adj[x]:
                if w == d:
                    return True
                if w not in seen and w not in visited:
                    seen.add(w)
                    queue.append(w)
        return False

    def dfs(u: int) -> None:
        nonlocal steps, capped
        for w, link in adj[u]:
            if capped:
                return
            steps += 1
            if steps > BYPASS_STEP_CAP:
                capped = True
                return
            if w in visited:
                continue
            m = member_of.get(link)
            if m is None:
                # within u's part (never after the return to S's part: see below)
                if w == d:
                    found()
                    continue
                if not reaches_d(w):
                    continue
                visited.add(w)
                dfs(w)
                visited.discard(w)
                continue
            pu, pw = st.part[u], st.part[w]
            if pu in left or pw in entered:
                continue
            passed.append((m, graph.pump_ends[m][0] == u))
            visited.add(w)
            if pw == p0:
                # back in S's part: the way's rest stays there and passes no member
                if rest_reaches(w):
                    found()
            else:
                left.add(pu)
                entered.add(pw)
                if reaches_d(w):
                    dfs(w)
                left.discard(pu)
                entered.discard(pw)
            visited.discard(w)
            passed.pop()

    dfs(s)
    return forward, backward, ways, capped


def bypass_reading(
    graph: Graph, view: View, members: Sequence[str], st: Structure | None = None
) -> BypassReading | None:
    """The members read along the bypass (``BypassReading``) when S's part is D's, else None.
    The strict condition first: an excursion whose two ends both lie strictly inside a bead and
    on the same side of every separator is undecided, and then nothing is read (final.md §1.7);
    else the oracle's directions."""
    st = st if st is not None else structure(graph, view, members)
    p0 = st.part[view.s]
    if st.part[view.d] != p0:
        return None
    seps = separators(_piping(graph, view, st, members), view.s, view.d)
    for x, y, _ in excursions(graph, st, members, p0):
        sides = inside_a_bead(x, seps)
        if sides is not None and sides == inside_a_bead(y, seps):
            return BypassReading(True, False, frozenset(), frozenset(), 0)
    forward, backward, count, capped = bypass_ways(graph, view, st, members)
    return BypassReading(False, capped, frozenset(forward), frozenset(backward), count)


def oriented_here(graph: Graph, station: Station) -> bool:
    """Whether this module's own reading tells the station's S from its D: some member faces only
    one way through the parts, or, where S's part is D's, along the bypass (``BypassReading``);
    a station it does not read is oriented by its duty's flow (the curve checks, t2)."""
    view = view_of(graph, station)
    if view is None:
        return False
    members = list(station.members)
    st = structure(graph, view, members)
    reading = bypass_reading(graph, view, members, st)
    if reading is None:
        return bool(only_against(st, view.s, view.d) or only_against(st, view.d, view.s))
    return reading.read


def bypass_outcome(
    graph: Graph,
    members: Sequence[str],
    station: Station | None,
    refusal: NotAStationError | None,
    mine: Found | None,
) -> tuple[str, int] | None:
    """For the report, the station without the PRV/PSV rule (``station``, or ``refusal`` for a
    reversal, read on the definition's station ``mine``) when its S's part is D's: how it reads
    along the bypass ('read: accepted', 'read: MEMBERS_OPPOSED', 'read: MEMBER_REVERSED', 'not
    read: undecided', 'not read: no member one way only', 'capped') and the ways enumerated;
    None for any other group."""
    if station is not None:
        view = view_of(graph, station)
    elif (
        refusal is not None and mine is not None and any(i.code in REVERSAL for i in refusal.issues)
    ):
        a, b = sorted(mine.pair)
        view = View(s=a, d=b, inside=mine.inside, links=mine.links)
    else:
        return None
    if view is None:
        return None
    reading = bypass_reading(graph, view, members)
    if reading is None:
        return None
    if reading.undecided:
        return "not read: undecided", 0
    if reading.capped:
        return "capped", reading.ways
    if not reading.read:
        return "not read: no member one way only", reading.ways
    if reading.to_d and reading.to_s:
        tie = len(reading.to_d) == len(reading.to_s)
        return f"read: {'MEMBERS_OPPOSED' if tie else 'MEMBER_REVERSED'}", reading.ways
    return "read: accepted", reading.ways


# --------------------------------------------------------------------------- station checks


def _component_order(project: Project, ids: Iterable[str]) -> tuple[str, ...]:
    wanted = set(ids)
    return tuple(c.id for c in project.components if c.id in wanted)


def vertex_of(graph: Graph, nodes: tuple[int, ...]) -> int | None:
    """The vertex of a station port's node tuple: one port node, or every port of one boundary;
    None for anything else (a centre, or nodes of several vertices)."""
    vertices = {graph.vertex[n] for n in nodes}
    if len(vertices) != 1:
        return None
    v = next(iter(vertices))
    if sorted(nodes) != sorted(graph.nodes[v]) or v in graph.centre:
        return None
    return v


def _link_component(built: BuiltNetwork, link: int) -> str | None:
    lk = built.network.links[link]
    return lk.component_id if lk.kind != LinkKind.CONNECTION else None


def view_of(graph: Graph, api: Station) -> View | None:
    """The API's station as a ``View`` (inside: the vertices its interior links touch, but S and
    D), or None when S or D is not one vertex."""
    s, d = vertex_of(graph, api.inlet), vertex_of(graph, api.outlet)
    if s is None or d is None or s == d:
        return None
    touched = {v for link in api.interior_links for v in graph.ends[link]}
    return View(s=s, d=d, inside=frozenset(touched - {s, d}), links=api.interior_links)


def station_problems(
    project: Project, built: BuiltNetwork, graph: Graph, api: Station, mine: Found
) -> list[str]:
    """(s2)-(s4): ``find_station``'s station against the second finder's."""
    problems: list[str] = []
    members = list(api.members)
    if tuple(members) != _component_order(project, members):
        problems.append(f"(s3) members {members} not in component order")
    view = view_of(graph, api)
    if view is None:
        return [*problems, f"(s2) S {api.inlet} or D {api.outlet} is not one port or boundary"]
    for v, port in ((view.s, api.inlet_port), (view.d, api.outlet_port)):
        if (port.component_id, port.port_id) != (graph.component[v], graph.port[v]):
            problems.append(f"(s2) {port} names another place than {graph.label[v]}")
    options = [(mine.pair, mine.links), *mine.alternatives]
    pair = frozenset((view.s, view.d))
    match = next((links for p, links in options if p == pair), None)
    if match is None:
        problems.append(
            f"(s2) S, D = {graph.label[view.s]}, {graph.label[view.d]}; the definition gives "
            f"{sorted(graph.label[v] for v in mine.pair)}"
        )
        return problems
    if api.interior_links != match:
        extra = sorted(built.network.links[i].key for i in api.interior_links - match)
        missing = sorted(built.network.links[i].key for i in match - api.interior_links)
        problems.append(f"(s3) interior links: extra {extra}, missing {missing}")
        return problems
    conns = [c.id for c in project.connections if built.connections[c.id].link_index in match]
    if list(api.interior_connection_ids) != conns:
        problems.append(f"(s3) interiorConnectionIds {list(api.interior_connection_ids)}, {conns}")
    with_link = {c for c in (_link_component(built, i) for i in match) if c is not None}
    with_port = {graph.component[v] for v in view.inside}
    listed = list(api.interior_component_ids)
    if listed != list(_component_order(project, listed)) or len(set(listed)) != len(listed):
        problems.append(f"(s3) interiorComponentIds {listed} not in component order")
    if not with_link <= set(listed) or not set(listed) <= with_link | with_port:
        problems.append(
            f"(s3) interiorComponentIds {listed}: with a link inside {sorted(with_link)}, with "
            f"a port inside {sorted(with_port)}"
        )
    st = structure(graph, view, members)
    expected = arrangement(st, view.s, view.d)
    if api.arrangement != expected:
        problems.append(f"(s4) arrangement {api.arrangement}, the definition gives {expected}")
    bypass = st.part[view.s] == st.part[view.d]
    if api.bypass != bypass:
        problems.append(f"(s4) bypass {api.bypass}, but S's part is D's: {bypass}")
    reading = bypass_reading(graph, view, members, st)
    if reading is None:
        against = only_against(st, view.s, view.d)
        if against:
            problems.append(f"(s4) accepted, but {sorted(against)} face only D -> S")
        return problems
    return problems + bypass_problems(reading, api.oriented)


def bypass_problems(reading: BypassReading, oriented: bool) -> list[str]:
    """(s4) for an accepted station whose S's part is D's, read from the API's S to its D: where
    an excursion is undecided, the station is reported unoriented (its S then set by the duty's
    flow or the finder's order: the curve checks); else no member faces only D -> S (S is the
    pumps' suction side), and the station is reported oriented exactly when some member faces
    only S -> D. A capped oracle checks nothing (counted by ``bypass_outcome``)."""
    if reading.undecided:
        if oriented:
            return ["(s4) an excursion along the bypass is undecided, but the station is oriented"]
        return []
    if reading.capped:
        return []
    problems: list[str] = []
    if reading.to_s:
        problems.append(
            f"(s4) accepted, but {sorted(reading.to_s)} face only D -> S along the bypass "
            "(S is not the pumps' suction side)"
        )
    if oriented != reading.read:
        problems.append(
            f"(s4) oriented {oriented}, but along the bypass {sorted(reading.to_d)} face only "
            f"S -> D and {sorted(reading.to_s)} only D -> S"
        )
    return problems


def refusal_problems(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    members: Sequence[str],
    error: NotAStationError,
    mine: Found | None,
    counts: Counter[str],
) -> list[str]:
    """(s1), (s5), (s6): a refusal against the second finder (``mine`` not ``Skipped``)."""
    codes = {i.code for i in error.issues}
    problems: list[str] = []
    if codes & STRUCTURAL:
        problems += _structural_reasons(project, built, graph, members, error, mine, counts)
        if mine is not None and mine.live:
            a, b = sorted(mine.pair)
            where = (
                f"the definition gives a station between {graph.label[a]} and {graph.label[b]} "
                f"({len(mine.links)} interior links{', its outside a loop' if mine.loop else ''})"
            )
            other = _other_reasons(project, built, graph, members, mine)
            if other:
                # refused either way: only the reason differs from the definition's
                counts["reason_differs"] += 1
                counts[f"reason_differs:{','.join(sorted(codes))}->{','.join(other)}"] += 1
            else:
                problems.append(f"(s1) refused ({sorted(codes)}), but {where}")
        return problems
    if mine is None or not mine.live:
        return [f"(s5) refused for {sorted(codes)}, but the definition gives no live station"]
    # the refusal holds for the definition's station or one tied with it (the API's choice)
    found = [
        _reversal_reasons(project, built, graph, members, error, o) for o in _options(graph, mine)
    ]
    return problems + (found[0] if all(found) else [])


def _options(graph: Graph, mine: Found) -> list[Found]:
    """The definition's station and those tied with it (``Found.alternatives``)."""
    out = [mine]
    for pair, links in mine.alternatives:
        inside = frozenset(v for link in links for v in graph.ends[link]) - pair
        out.append(
            dataclasses.replace(mine, pair=pair, inside=inside, links=links, alternatives=())
        )
    return out


def _reversal_reasons(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    members: Sequence[str],
    error: NotAStationError,
    mine: Found,
) -> list[str]:
    """(s5) for one station of the definition: the reversal and PRV/PSV reasons hold there."""
    codes = {i.code for i in error.issues}
    problems: list[str] = []
    a, b = sorted(mine.pair)
    view = View(s=a, d=b, inside=mine.inside, links=mine.links)
    st = structure(graph, view, members)
    reading = bypass_reading(graph, view, members, st)
    one_way: set[str] | frozenset[str]
    other_way: set[str] | frozenset[str]
    if reading is None:
        # through the parts: facing a -> b only, and b -> a only
        one_way, other_way = only_against(st, b, a), only_against(st, a, b)
        faces = f"facing {sorted(facing(st, a, b))} one way, {sorted(facing(st, b, a))} the other"
    else:
        # along the bypass (S's part is D's): nothing where an excursion is undecided
        one_way, other_way = reading.to_d, reading.to_s
        faces = (
            "an excursion along the bypass undecided: not read"
            if reading.undecided
            else f"along the bypass facing {sorted(reading.forward)} one way, "
            f"{sorted(reading.backward)} the other"
        )
    for issue in error.issues:
        if issue.code in REVERSAL:
            if reading is not None and reading.capped:
                continue  # the oracle stopped: not checked (counted by bypass_outcome)
            named = set(issue.component_ids)
            holds = bool(one_way) and bool(other_way)
            # a tie names every member facing a way; else the minority facing only D -> S
            tie = len(one_way) == len(other_way)
            shown = (
                named == one_way | other_way
                if issue.code == "MEMBERS_OPPOSED"
                else not tie and named == min(one_way, other_way, key=len)
            )
            if not named or not named <= set(members) or not holds or not shown:
                problems.append(
                    f"(s5) {issue.code} names {issue.component_ids}: not shown ({faces})"
                )
        elif issue.code != "PRESSURE_CONTROL_INSIDE":
            problems.append(f"(s5) unknown refusal {issue.code}")
    if "PRESSURE_CONTROL_INSIDE" in codes:
        # one issue per valve: together they name every active PRV and PSV inside
        valves = sorted(
            c for i in error.issues if i.code == "PRESSURE_CONTROL_INSIDE" for c in i.component_ids
        )
        inside = sorted(
            c.id
            for c in project.components
            if isinstance(c, ControlValve)
            and c.valve_type in ("prv", "psv")
            and c.status == "active"
            and built.valves[c.id].link_index in mine.links
        )
        if valves != inside:
            problems.append(f"(s5) PRESSURE_CONTROL_INSIDE names {valves}; inside: {inside}")
        reversed_ = next(
            ((i.code, i.component_ids) for i in error.issues if i.code in REVERSAL), None
        )
        problems += _with_controls_open(project, members, inside, mine, reversed_)
    return problems


def _other_reasons(
    project: Project, built: BuiltNetwork, graph: Graph, members: Sequence[str], mine: Found
) -> list[str]:
    """The reasons the definition itself refuses ``mine`` for: MEMBER_REVERSED (a minority) or
    MEMBERS_OPPOSED (a tie) when in neither orientation every member avoids facing only the
    other way, PRESSURE_CONTROL_INSIDE when an active PRV or PSV is inside; [] when the station
    would be accepted."""
    a, b = sorted(mine.pair)
    view = View(s=a, d=b, inside=mine.inside, links=mine.links)
    st = structure(graph, view, members)
    out = []
    reading = bypass_reading(graph, view, members, st)
    one_way: set[str] | frozenset[str]
    other_way: set[str] | frozenset[str]
    if reading is None:
        one_way, other_way = only_against(st, b, a), only_against(st, a, b)
    elif reading.capped:
        one_way = other_way = frozenset()  # the oracle stopped: no reason read (counted)
    else:
        # along the bypass; none read where an excursion is undecided
        one_way, other_way = reading.to_d, reading.to_s
    if one_way and other_way:
        out.append("MEMBERS_OPPOSED" if len(one_way) == len(other_way) else "MEMBER_REVERSED")
    if any(
        isinstance(c, ControlValve)
        and c.valve_type in ("prv", "psv")
        and c.status == "active"
        and built.valves[c.id].link_index in mine.links
        for c in project.components
    ):
        out.append("PRESSURE_CONTROL_INSIDE")
    return out


def _with_controls_open(
    project: Project,
    members: Sequence[str],
    valves: Sequence[str],
    mine: Found,
    reversed_: tuple[str, list[str]] | None,
) -> list[str]:
    """(s5): ``find_station`` with ``valves`` failed open finds the second finder's station, or,
    when the refusal also named reversed members (``reversed_``: the code and the members),
    refuses for them only."""
    data = project.model_dump(mode="json", by_alias=True, exclude_unset=True)
    for comp in data["components"]:
        if comp["id"] in valves:
            comp["status"] = "failed_open"
    opened = Project.model_validate(data)
    built = build_network(opened, fluid_properties(opened.fluid))
    try:
        api = find_station(opened, built, members)
    except NotAStationError as ex:
        found = sorted((i.code, sorted(i.component_ids)) for i in ex.issues)
        if reversed_ is not None and found == [(reversed_[0], sorted(reversed_[1]))]:
            return []
        return [f"(s5) with {list(valves)} failed open, refused: {found}"]
    if reversed_ is not None:
        return [f"(s5) with {list(valves)} failed open, {reversed_[1]} are no longer reversed"]
    graph = graph_of(built)
    problems = station_problems(opened, built, graph, api, mine)
    return [f"{p} (with {list(valves)} failed open)" for p in problems]


def _structural_reasons(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    members: Sequence[str],
    error: NotAStationError,
    mine: Found | None,
    counts: Counter[str],
) -> list[str]:
    """(s6): each structural reason's named elements."""
    problems: list[str] = []
    inside_kinds = ("FIXED_HEAD_INSIDE", "ASSIGNED_FLOW_INSIDE", "OTHER_PUMP_INSIDE")
    named_inside = {c for i in error.issues if i.code in inside_kinds for c in i.component_ids}
    if named_inside:
        # the barriers these reasons name, lifted together, leave a station by structure; or,
        # where several fixed heads are named ("one more place than a station has"), each of
        # them lifted alone does (lifting them all can leave none)
        def vertices(ids: Iterable[str]) -> set[int]:
            return {v for v in range(len(graph.label)) if graph.component[v] in set(ids)}

        heads = {c for i in error.issues if i.code == "FIXED_HEAD_INSIDE" for c in i.component_ids}
        together = second_station(graph, members, vertices(named_inside))
        stations: list[Found | Skipped | None] = [together]
        if together is None and len(heads) > 1:
            stations = [
                second_station(graph, members, vertices((named_inside - heads) | {h}))
                for h in sorted(heads)
            ]
        if any(isinstance(f, Skipped) for f in stations):
            counts["reason_unchecked"] += 1
        elif any(f is None for f in stations):
            problems.append(
                f"(s6) {sorted(i.code for i in error.issues if i.code in inside_kinds)} name "
                f"{sorted(named_inside)}, but with them lifted the definition gives no station"
            )
        else:
            valves = {
                c
                for i in error.issues
                if i.code == "PRESSURE_CONTROL_INSIDE"
                for c in i.component_ids
            }
            if valves:
                # each named valve lies inside a station some lift finds: all the named
                # elements together, or one alone (lifting more can give a smaller station)
                counts["pressure_control_beside_a_lift"] += 1
                links = {link for f in stations if isinstance(f, Found) for link in f.links}
                for element in sorted(named_inside):
                    one = second_station(graph, members, vertices({element}))
                    if isinstance(one, Found):
                        links |= one.links
                inside = {
                    c.id
                    for c in project.components
                    if isinstance(c, ControlValve)
                    and c.valve_type in ("prv", "psv")
                    and c.status == "active"
                    and built.valves[c.id].link_index in links
                }
                if not valves <= inside:
                    problems.append(
                        f"(s6) PRESSURE_CONTROL_INSIDE names {sorted(valves)}; inside a station "
                        f"with {sorted(named_inside)} lifted, together or alone: {sorted(inside)}"
                    )
    for issue in error.issues:
        named = set(issue.component_ids)
        if issue.code in inside_kinds:
            kind = {
                "FIXED_HEAD_INSIDE": graph.boundary,
                "ASSIGNED_FLOW_INSIDE": graph.assigned,
                "OTHER_PUMP_INSIDE": anchors(graph, members) - graph.boundary - graph.assigned,
            }[issue.code]
            if not named or not all(any(graph.component[v] == c for v in kind) for c in named):
                problems.append(
                    f"(s6) {issue.code} names {issue.component_ids}: not all of its kind"
                )
        elif issue.code == "DIFFERENT_BOUNDARIES":
            problem = _different_boundaries(project, members, named)
            if problem:
                problems.append(f"(s6) DIFFERENT_BOUNDARIES names {issue.component_ids}: {problem}")
        elif issue.code == "NO_WAY_THROUGH":
            pairs = (
                [sorted({graph.component[v] for v in o.pair}) for o in _options(graph, mine)]
                if mine is not None
                else []
            )
            pair = pairs[0] if pairs else None
            if (
                mine is None
                or mine.live
                or (sorted(named) not in pairs and not _a_dead_pair(graph, members, named))
            ):
                problems.append(
                    f"(s6) NO_WAY_THROUGH names {issue.component_ids}; the definition's pair: "
                    f"{pair} ({'live' if mine is not None and mine.live else 'dead or none'})"
                )
        elif issue.code == "NO_SEPARATING_PORTS" and len(issue.component_ids) == 1:
            problem = _one_place(graph, members, issue.component_ids[0])
            if problem:
                problems.append(f"(s6) NO_SEPARATING_PORTS at one place: {problem}")
    return problems


def _a_dead_pair(graph: Graph, members: Sequence[str], named: set[str]) -> bool:
    """Whether some pair of places of the components ``named`` is a station by the definition
    whose members lie on no simple path between its places (any such dead pair names the
    refusal: none of them passes a flow through the members)."""
    starts = {v for m in members for v in graph.pump_ends[m]}
    barriers = anchors(graph, members)
    member_links = frozenset(graph.pump_link[m] for m in members)
    ids = sorted(named)
    if len(ids) != 2:
        return False
    first = [v for v in range(len(graph.label)) if graph.component[v] == ids[0]]
    second = [v for v in range(len(graph.label)) if graph.component[v] == ids[1]]
    for a in first:
        for b in second:
            if a == b or a in graph.centre or b in graph.centre:
                continue
            found = _evaluate(graph, frozenset((a, b)), starts, member_links, barriers)
            if found is not None and not _on_a_way(graph, a, b, found[1], member_links):
                return True
    return False


def _one_place(graph: Graph, members: Sequence[str], component: str) -> str:
    """'' when some vertex of ``component`` alone cuts the members off from every barrier."""
    starts = {v for m in members for v in graph.pump_ends[m]}
    barriers = anchors(graph, members)
    for v in range(len(graph.label)):
        if graph.component[v] != component or v in graph.centre:
            continue
        rest = _reach(graph, starts - {v}, barriers | {v}) - {v}
        if not rest & barriers:
            return ""
    return f"no port of {component} alone cuts the members off from every fixed head"


def _chain_end(project: Project, start: tuple[str, str]) -> str | None:
    """Follow the pipe from port ``start`` ('componentId', 'portId') through two-port elements
    (in at one port, out at the other) to the first other component; its id when it is a
    reservoir or reference node, else None."""
    comps = {c.id: c for c in project.components}
    peer: dict[tuple[str, str], tuple[str, str]] = {}
    for conn in project.connections:
        a = (conn.from_component_id, conn.from_port_id)
        b = (conn.to_component_id, conn.to_port_id)
        peer[a], peer[b] = b, a
    at, seen = start, set()
    while (other := peer.get(at)) is not None:
        comp = comps[other[0]]
        if isinstance(comp, Reservoir | IdealReferenceNode):
            return comp.id
        if not isinstance(comp, TWO_PORT) or comp.id in seen:
            return None
        seen.add(comp.id)
        p0, p1 = (p.id for p in comp.ports)
        at = (comp.id, p1 if other[1] == p0 else p0)
    return None


def _different_boundaries(project: Project, members: Sequence[str], named: set[str]) -> str:
    """'' when the named boundaries, two or more, are where the members' own chains end, all
    from their suctions or all from their discharges."""
    if len(named) < 2:
        return "fewer than two boundaries"
    for port in ("suction", "discharge"):
        ends = {_chain_end(project, (m, port)) for m in members} - {None}
        if named <= ends:
            return ""
    return "not where the members' own chains end"


# --------------------------------------------------------------------------- reported values


class Reported:
    """The case's reported values on the graph. Every drop is an EGL difference as reported (a
    connection's, valve's, relief valve's, equipment item's or orifice plate's headLoss, a
    branch's path losses), so that a sum along any walk telescopes (proposal §2.4)."""

    def __init__(self, built: BuiltNetwork, graph: Graph, state: SolvedState) -> None:
        self.built = built
        self.graph = graph
        self.state = state

    def drop(self, link: int, frm: int) -> float | None:
        """EGL(frm) − EGL(other end) across ``link`` as reported, or None (not reported; a pump
        only when running: its head is its EGL rise)."""
        lk = self.built.network.links[link]
        st = self.state
        value: float | None = None
        if lk.kind == LinkKind.PUMP:
            pr = st.pump_results.get(lk.component_id or "")
            value = -pr.operating_head if pr is not None and pr.status == "running" else None
        elif lk.kind == LinkKind.CONNECTION:
            lr = st.link_results.get(lk.connection_id or "")
            value = lr.head_loss if lr is not None else None
        elif lk.kind == LinkKind.VALVE:
            # a relief valve is a valve link with a result of its own (no ValveResult)
            cid = lk.component_id or ""
            vr = st.valve_results.get(cid)
            rr = st.relief_valve_results.get(cid)
            value = vr.head_loss if vr is not None else rr.head_loss if rr is not None else None
        elif lk.kind == LinkKind.EQUIPMENT:
            er = st.equipment_results.get(lk.component_id or "")
            value = er.head_loss if er is not None else None
        elif lk.kind == LinkKind.ORIFICE:
            orr = st.orifice_results.get(lk.component_id or "")
            value = orr.head_loss if orr is not None else None
        elif lk.kind == LinkKind.BRANCH_LEG:
            # centre -> port; the centre stands at the combined port's EGL (offset 0 there)
            offset = self._offset(lk.component_id or "", lk.port_id or "")
            value = None if offset is None else -offset
        if value is None or not math.isfinite(value):
            return None
        return value if frm == self.graph.ends[link][0] else -value

    def _offset(self, comp: str, port: str) -> float | None:
        """EGL(port) − EGL(combined port) from ``pathHeadLosses``: a diverging path loses
        EGL(combined) − EGL(port), a converging one EGL(port) − EGL(combined). A branch without
        a flow pattern reports no path losses: EGL(port) − EGL(its first port) from the node
        results then, or 0 for an ideal junction in a floating section (no node results)."""
        br = self.state.branch_results.get(comp)
        if br is None:
            return None
        if br.combined_port_id is None:
            # no flow pattern (no path losses): the ports' reported EGLs against the first, or
            # none at all for an ideal junction (no loss, as its correlation says)
            nodes = self.state.node_results
            here, first = nodes.get(f"{comp}:{port}"), nodes.get(f"{comp}:{min(br.port_flows)}")
            if here is not None and first is not None:
                return here.egl - first.egl
            return 0.0 if br.loss_model == "ideal" else None
        if port == br.combined_port_id:
            return 0.0
        loss = br.path_head_losses.get(port)
        if loss is None:
            return None
        return -loss if br.pattern.startswith("diverging") else loss

    def potentials(self, start: int, vertices: set[int], links: set[int]) -> dict[int, float]:
        """EGL(v) − EGL(start) for every vertex of ``vertices`` reached from ``start`` through
        ``links``, the reported drops summed along a breadth-first walk."""
        phi = {start: 0.0}
        queue = deque([start])
        while queue:
            u = queue.popleft()
            for v, link in self.graph.adjacent[u]:
                if link not in links or v in phi or v not in vertices:
                    continue
                drop = self.drop(link, u)
                if drop is None:
                    continue
                phi[v] = phi[u] - drop
                queue.append(v)
        return phi

    def egl(self, v: int) -> float | None:
        g = self.graph
        node = self.built.network.nodes[g.nodes[v][0]]
        if v in g.boundary:
            br = self.state.boundary_results.get(node.component_id)
            return br.egl if br is not None else None
        nr = self.state.node_results.get(node.key)
        return nr.egl if nr is not None else None

    def flow(self, link: int) -> float:
        """The reported flow of a link, start -> end (0 when it has no result)."""
        lk = self.built.network.links[link]
        st = self.state
        if lk.kind == LinkKind.CONNECTION:
            lr = st.link_results.get(lk.connection_id or "")
            return lr.flow if lr is not None else 0.0
        if lk.kind == LinkKind.VALVE:
            cid = lk.component_id or ""
            vr = st.valve_results.get(cid)
            rr = st.relief_valve_results.get(cid)
            return vr.flow if vr is not None else rr.flow if rr is not None else 0.0
        if lk.kind == LinkKind.EQUIPMENT:
            er = st.equipment_results.get(lk.component_id or "")
            return er.flow if er is not None else 0.0
        if lk.kind == LinkKind.ORIFICE:
            orr = st.orifice_results.get(lk.component_id or "")
            return orr.flow if orr is not None else 0.0
        if lk.kind == LinkKind.PUMP:
            pr = st.pump_results.get(lk.component_id or "")
            return pr.operating_flow if pr is not None and pr.status == "running" else 0.0
        br = st.branch_results.get(lk.component_id or "")
        # a leg runs centre -> port; portFlows are positive into the component at the port
        return -br.port_flows.get(lk.port_id or "", 0.0) if br is not None else 0.0

    def outflow(self, v: int, links: frozenset[int]) -> float:
        """The net reported flow from vertex ``v`` into the links of ``links`` touching it."""
        total = 0.0
        for _, link in self.graph.adjacent[v]:
            if link in links:
                q = self.flow(link)
                total += q if self.graph.ends[link][0] == v else -q
        return total

    def q_max(self) -> float:
        """The largest reported flow (the scale of the solver's continuity tolerance)."""
        st = self.state
        flows = [abs(r.flow) for r in st.link_results.values()]
        flows += [abs(r.operating_flow) for r in st.pump_results.values()]
        flows += [abs(r.flow) for r in st.valve_results.values()]
        flows += [abs(r.flow) for r in st.equipment_results.values()]
        flows += [abs(r.flow) for r in st.orifice_results.values()]
        flows += [abs(r.flow) for r in st.relief_valve_results.values()]
        flows += [abs(q) for r in st.branch_results.values() for q in r.port_flows.values()]
        return max(flows, default=0.0)


# --------------------------------------------------------------------------- curve checks


def continuity_slack(nodes: int, q_scale: float) -> float:
    """The solver's continuity tolerance summed over ``nodes`` nodes (and two more)."""
    return (nodes + 2) * (CONTINUITY_RTOL * q_scale + CONTINUITY_ATOL)


def _close(x: float, y: float, slack: float) -> bool:
    return abs(x - y) <= slack


@dataclass
class CurveRecord:
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    ratios: dict[str, float] = field(default_factory=dict)
    """The largest |difference| / allowance of each tolerance-checked identity."""
    maxima: dict[str, float] = field(default_factory=dict)
    """The largest value of each quantity reported as such (m or m³/s)."""

    def ratio(self, name: str, diff: float, allowance: float) -> None:
        r = abs(diff) / allowance if allowance > 0 else (0.0 if diff == 0 else math.inf)
        self.ratios[name] = max(self.ratios.get(name, 0.0), r)

    def most(self, name: str, value: float) -> None:
        self.maxima[name] = max(self.maxima.get(name, 0.0), value)

    def merge(self, other: "CurveRecord") -> None:
        self.problems += other.problems
        self.notes += other.notes
        self.counts.update(other.counts)
        for k, v in other.ratios.items():
            self.ratios[k] = max(self.ratios.get(k, 0.0), v)
        for k, v in other.maxima.items():
            self.most(k, v)


def curve_problems(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    state: SolvedState,
    station: Station,
    curve: GroupCurve,
) -> CurveRecord:
    """(d)-(h) for one station's group curve against the case's solved state."""
    rec = CurveRecord()
    if curve.station != station:
        # a station no member orients (through the parts or along a bypass: this module's own
        # reading, and the API's) is oriented by its duty's flow
        if station.oriented or curve.station != station.swapped() or oriented_here(graph, station):
            rec.problems.append("(s3) group_curve's station is not find_station's")
            return rec
        rec.counts["swapped"] += 1
        station = curve.station
    if not state.converged:
        rec.counts["not_converged"] += 1
        if curve.converged or curve.duty or curve.points or curve.duty_check or curve.head_range:
            rec.problems.append("(e) the case did not converge, but the curve has a duty")
        return rec
    view = view_of(graph, station)
    if view is None:
        rec.problems.append("(s2) the station's S or D is not one port or boundary")
        return rec
    if curve.duty is None:
        rec.problems += _no_duty(graph, state, view, curve, rec)
        return rec
    if not curve.converged or curve.duty_check is None:
        rec.problems.append("(e) the case converged, but the curve has no duty check")
        return rec
    members = list(station.members)
    st = structure(graph, view, members)
    reported = Reported(built, graph, state)
    rec.problems += _duty_against_solve(reported, view, curve.duty, members, rec)
    rec.problems += _identities(graph, reported, st, view, curve.duty, station.arrangement, rec)
    rec.problems += _duty_check(built, curve, rec)
    rec.problems += _points(built, graph, view, curve, rec)
    rec.problems += _grid(project, built, st, view, curve)
    return rec


def _no_duty(
    graph: Graph, state: SolvedState, view: View, curve: GroupCurve, rec: CurveRecord
) -> list[str]:
    """(e): a converged case gives no duty only when S or D is closed off (a port without a
    node result whose component an ISOLATED_SECTION flag names) or lies in a floating section
    (a port without a node result where an UNDETERMINED_PRESSURE flag is raised, the API's
    message saying so); and then nothing else."""
    rec.counts["closed_off"] += 1
    isolated = {
        c.strip()
        for f in state.flags
        if f.code == "ISOLATED_SECTION"
        for c in str(f.details.get("componentIds", "")).split(",")
    }
    closed = [
        graph.label[v]
        for v in (view.s, view.d)
        if v not in graph.boundary
        and graph.label[v] not in state.node_results
        and graph.component[v] in isolated
    ]
    undetermined = any(f.code == "UNDETERMINED_PRESSURE" for f in state.flags)
    unlevelled = [
        graph.label[v]
        for v in (view.s, view.d)
        if v not in graph.boundary and graph.label[v] not in state.node_results
    ]
    floating = bool(unlevelled) and undetermined and "UNDETERMINED_PRESSURE" in curve.message
    if floating:
        # S or D in a floating section (UNDETERMINED_PRESSURE) and the other not, or each in
        # its own: /solve gives no level to compare them, and the API says so
        rec.counts["floating_no_duty"] += 1
    problems = []
    if not closed and not floating:
        problems.append(f"(e) the case converged, but the curve has no duty: {curve.message!r}")
    if not curve.converged or curve.points or curve.duty_check or curve.head_range:
        problems.append("(e) no duty, but a check, points or a head range")
    if not curve.message:
        problems.append("(e) no duty and no message")
    return problems


def _duty_against_solve(
    reported: Reported, view: View, duty: PumpGroupDuty, members: list[str], rec: CurveRecord
) -> list[str]:
    """(e)."""
    problems: list[str] = []
    state = reported.state
    if [m.pump_id for m in duty.members] != members:
        problems.append(f"(e) duty members {[m.pump_id for m in duty.members]}, not {members}")
    for m in duty.members:
        pr = state.pump_results.get(m.pump_id)
        if pr is None:
            if m.head is not None:
                problems.append(f"(e) {m.pump_id} has no pump result but a head {m.head}")
            continue
        want = (pr.status, pr.speed, pr.operating_flow if pr.status == "running" else 0.0)
        got = (m.status, m.speed, m.flow)
        if got != want or m.head != pr.operating_head:
            problems.append(
                f"(e) {m.pump_id}: duty (status, speed, flow) {got}, head {m.head}; /solve "
                f"{want}, head {pr.operating_head}"
            )
    egl_s, egl_d = reported.egl(view.s), reported.egl(view.d)
    if egl_s is not None and egl_d is not None:
        if duty.inlet_egl != egl_s or duty.head != egl_d - egl_s:
            problems.append(
                f"(e) duty rise {duty.head!r} at EGL(S) {duty.inlet_egl!r}; /solve: "
                f"{egl_d - egl_s!r} at {egl_s!r}"
            )
    else:
        # a floating section (UNDETERMINED_PRESSURE): /solve gives head differences only, so
        # the rise is read along a walk from S to D, running members included
        rec.counts["floating_duty"] += 1
        vertices = set(view.inside | {view.s, view.d})
        phi = reported.potentials(view.s, vertices, set(view.links))
        if view.d not in phi:
            # /solve reports no EGL at S or D and no walk of reported values joins them (a pump
            # beside a floating section has no result): the rise is not checkable here
            rec.counts["floating_unwalkable"] += 1
            rec.notes.append(
                f"floating rise {duty.head!r} not checkable: EGL(S) {egl_s!r}, EGL(D) {egl_d!r}, "
                "no walk of reported values joins S to D"
            )
        else:
            rec.ratio("floating rise", duty.head - phi[view.d], ROUTE_TOL)
            if not _close(duty.head, phi[view.d], ROUTE_TOL):
                problems.append(
                    f"(e) duty rise {duty.head!r}; the walk from S to D {phi[view.d]!r}"
                )
    q_max = reported.q_max()
    q_s = reported.outflow(view.s, view.links)
    # the reported flows at S, a branch's port flows read from its pipes: one node's continuity
    at_s = continuity_slack(0, q_max)
    rec.ratio("station flow vs S", duty.flow - q_s, at_s)
    if not _close(duty.flow, q_s, at_s):
        problems.append(f"(e) station flow {duty.flow!r}; the reported flow from S {q_s!r}")
    q_d = -reported.outflow(view.d, view.links)
    slack = continuity_slack(len(view.inside), q_max)
    rec.ratio("S vs D", q_s - q_d, slack)
    if not _close(q_s, q_d, slack):
        problems.append(f"(e) flow in at S {q_s!r}, out at D {q_d!r}")
    return problems


def _identities(
    graph: Graph,
    reported: Reported,
    st: Structure,
    view: View,
    duty: PumpGroupDuty,
    arrangement_: str,
    rec: CurveRecord,
) -> list[str]:
    """(f)."""
    problems: list[str] = []
    running = [m for m in duty.members if m.status == "running"]
    q_st = duty.flow
    if arrangement_ == "mixed":
        if any(m.share is not None or m.route_head_loss is not None for m in duty.members):
            problems.append("(f) a mixed station with shares or route losses")
        if duty.interstage_head_loss is not None:
            problems.append("(f) a mixed station with an interstage loss")
        return problems
    vertices = set(view.inside | {view.s, view.d})
    member_links = {graph.pump_link[m.pump_id] for m in duty.members}
    walk_links = set(view.links - member_links)
    slack = continuity_slack(len(view.inside), reported.q_max())
    if arrangement_ == "parallel":
        total = sum(m.flow for m in running)
        rec.ratio("parallel duty sum", q_st - total, slack)
        if not _close(q_st, total, slack):
            problems.append(f"(f) station flow {q_st!r}, running members' sum {total!r}")
        if duty.interstage_head_loss is not None:
            problems.append("(f) a parallel station with an interstage loss")
        from_s = reported.potentials(view.s, vertices - {view.d}, walk_links)
        from_d = reported.potentials(view.d, vertices - {view.s}, walk_links)
        for m in duty.members:
            # no share where the station's flow is zero to the solve's continuity (the API
            # tests one node's tolerance on the solver's flows; the slack is looser)
            if m.share is None:
                if abs(q_st) > slack:
                    problems.append(f"(f) {m.pump_id}: no share, but a station flow {q_st!r}")
            elif q_st == 0.0 or not _close(
                m.share, m.flow / q_st, EXACT_RTOL * max(1.0, abs(m.flow / q_st))
            ):
                share = m.flow / q_st if q_st != 0.0 else None
                problems.append(f"(f) {m.pump_id}: share {m.share!r}, flow / station {share!r}")
            if m.status != "running" or m.head is None:
                if m.route_head_loss is not None:
                    problems.append(f"(f) {m.pump_id} is not running but has a route loss")
                continue
            if m.route_head_loss is None:
                problems.append(f"(f) {m.pump_id} runs in parallel with no route loss")
                continue
            if m.route_head_loss != m.head - duty.head:
                problems.append(
                    f"(f) {m.pump_id}: route loss {m.route_head_loss!r} is not head − rise "
                    f"{m.head - duty.head!r}"
                )
            suction, discharge = graph.pump_ends[m.pump_id]
            if suction not in from_s or discharge not in from_d:
                problems.append(f"(f) {m.pump_id}: no reported walk from S to it or on to D")
                continue
            walked = -from_s[suction] + from_d[discharge]
            rec.ratio("route loss", m.route_head_loss - walked, ROUTE_TOL)
            if not _close(m.route_head_loss, walked, ROUTE_TOL):
                problems.append(
                    f"(f) {m.pump_id}: route loss {m.route_head_loss!r}, the reported losses on "
                    f"its way sum to {walked!r}"
                )
        return problems
    # series
    for m in running:
        rec.ratio("series duty flow", m.flow - q_st, slack)
        if not _close(m.flow, q_st, slack):
            problems.append(f"(f) {m.pump_id} carries {m.flow!r}, the station {q_st!r}")
    if any(m.route_head_loss is not None for m in duty.members):
        problems.append("(f) a series station with route losses")
    all_running = len(running) == len(duty.members) and all(m.head is not None for m in running)
    if not all_running:
        if duty.interstage_head_loss is not None or any(m.share is not None for m in running):
            problems.append("(f) series with a member not running, but shares or a loss")
        return problems
    heads = [m.head for m in duty.members if m.head is not None]
    total_head = math.fsum(heads)
    for m in duty.members:
        share = m.head / total_head if m.head is not None and total_head != 0.0 else None
        if (m.share is None) != (share is None) or (
            m.share is not None
            and share is not None
            and not _close(m.share, share, EXACT_RTOL * max(1.0, abs(share)))
        ):
            problems.append(f"(f) {m.pump_id}: share {m.share!r}, head / sum {share!r}")
    if duty.interstage_head_loss is None:
        return [*problems, "(f) series, every member running, but no interstage loss"]
    scale = sum(abs(h) for h in heads) + abs(duty.head)
    if not _close(duty.interstage_head_loss, total_head - duty.head, EXACT_RTOL * scale):
        problems.append(f"(f) interstage loss {duty.interstage_head_loss!r} is not sum − rise")
    way = next((w for w in ways(st, view.s, view.d) if len(w) == len(duty.members)), None)
    if way is None or not all(forward for _, forward in way):
        return [*problems, "(f) series, but no way from S to D passes every member forward"]
    walked, at = 0.0, view.s
    for pid, _ in way:
        suction, discharge = graph.pump_ends[pid]
        phi = reported.potentials(at, vertices, walk_links)
        if suction not in phi:
            return [*problems, f"(f) no reported walk from {graph.label[at]} to {pid}"]
        walked -= phi[suction]
        at = discharge
    phi = reported.potentials(at, vertices, walk_links)
    if view.d not in phi:
        return [*problems, f"(f) no reported walk from {graph.label[at]} to D"]
    walked -= phi[view.d]
    rec.ratio("interstage loss", duty.interstage_head_loss - walked, ROUTE_TOL)
    if not _close(duty.interstage_head_loss, walked, ROUTE_TOL):
        problems.append(
            f"(f) interstage loss {duty.interstage_head_loss!r}, the reported losses from S "
            f"through the members to D sum to {walked!r}"
        )
    return problems


def _within(value: float | None, ref: float) -> bool:
    return value is not None and abs(value - ref) <= max(DUTY_RTOL * abs(ref), DUTY_FLOOR)


def held_in_solve(
    built: BuiltNetwork, members: Iterable[PumpGroupDutyMember | GroupMemberPoint]
) -> dict[str, str]:
    """The members held running (CLAUDE.md D9 as of 1.6.5), each with its numbers: a
    fixed-speed member running at forward flow (Q >= −Qtol) whose head lies above its shutoff
    head s²H₀(0) + Htol and within its curve's highest point s²H₀,max + Htol at its speed. EPANET
    2.2's pumpstatus closes a running pump above s²H₀(0) + Htol, so a solve reports one there
    only where it holds it (``_held_member``)."""
    out: dict[str, str] = {}
    for m in members:
        data = built.pumps[m.pump_id]
        if m.status != "running" or m.head is None or data.control is not None:
            continue
        shutoff = data.curve.shutoff_head(m.speed)
        if _held_member(data, m.speed, m.head, m.flow, shutoff) is None:
            out[m.pump_id] = (
                f"{m.pump_id} (head {m.head:.6g} m above s²H₀(0) + Htol "
                f"{shutoff + HTOL:.6g} m, within s²H₀,max + Htol "
                f"{_peak_head(data, m.speed) + HTOL:.6g} m, flow {m.flow:.6g} m³/s)"
            )
    return out


def _peak_head(data: PumpData, speed: float) -> float:
    peak = data.curve.highest_point(speed)
    assert peak is not None
    return peak.head


def _held_member(
    data: PumpData, speed: float, head: float, flow: float, shutoff: float
) -> str | None:
    """None where a running member that is not regulating, with ``head`` above its shutoff
    head + Htol, may be held running (CLAUDE.md D9 as of 1.6.5, ``held_pump_status``: a
    fixed-speed pump at forward flow, its head within its curve's highest point s²H₀,max + Htol
    at its speed, ``PumpCurveModel.highest_point``); else why not, in words."""
    if head <= shutoff + HTOL:
        return "not above its shutoff head + Htol"
    if data.control is not None:
        return "a speed-controlled pump, never held (CLAUDE.md D9)"
    peak = data.curve.highest_point(speed)
    if peak is None:
        return "its curve rises nowhere above its shutoff head"
    if head > peak.head + HTOL:
        return f"above its curve's highest point {peak.head!r} + Htol too"
    if flow < -QTOL:
        return f"at a reverse flow {flow!r}"
    return None


def closed_head_is_rise(built: BuiltNetwork, graph: Graph, view: View, pump_id: str) -> bool:
    """Whether the head across member ``pump_id`` closed is the station's rise EGL(D) − EGL(S)
    at any rise (the station alone, S and D fixed heads): its suction reaches S, and its
    discharge D, through a chain that carries its flow alone (``_own_chain``). Closed, that
    chain carries no flow and loses no head, and the junction it ends at stays at S's or D's
    level, so closing the member moves no other element's head or flow (the closed test of
    CLAUDE.md D9 as of 1.6.5, decided without a solve)."""
    suction, discharge = graph.pump_ends[pump_id]
    link = graph.pump_link[pump_id]
    return _own_chain(built, graph, view, suction, link, view.s) and _own_chain(
        built, graph, view, discharge, link, view.d
    )


def _ideal_junction(built: BuiltNetwork, component_id: str) -> bool:
    comp = built.components[component_id]
    return isinstance(comp, TeeBranch | WyeBranch) and comp.loss_model == "ideal"


def _own_chain(
    built: BuiltNetwork, graph: Graph, view: View, start: int, link: int, place: int
) -> bool:
    """Whether vertex ``start``, left through ``link``, reaches ``place`` (S or D) through
    vertices with no other link (so every link of the way carries one flow, the member's) along
    pipes (no loss at zero flow) and legs of ideal tees and wyes (no loss at any flow), ending
    at ``place`` itself or at an ideal junction's centre one of whose ports ``place`` is (that
    centre at ``place``'s level, whatever flows through the junction)."""
    net = built.network
    v, came, seen = start, link, {start}
    while v != place:
        others = [(u, k) for u, k in graph.adjacent[v] if k != came]
        if v in graph.centre:
            if not _ideal_junction(built, graph.component[v]):
                return False
            return any(u == place and k in view.links for u, k in others)
        if len(others) != 1 or v in graph.boundary or v in graph.assigned:
            return False
        u, k = others[0]
        lk = net.links[k]
        own = lk.kind == LinkKind.CONNECTION or (
            lk.kind == LinkKind.BRANCH_LEG and _ideal_junction(built, lk.component_id or "")
        )
        if not own or k not in view.links or u in seen:
            return False
        seen.add(u)
        v, came = u, k
    return True


def _duty_check(built: BuiltNetwork, curve: GroupCurve, rec: CurveRecord) -> list[str]:
    """(d), but for the fraction of disagreements (counted in ``rec``)."""
    problems: list[str] = []
    duty, check = curve.duty, curve.duty_check
    assert duty is not None
    assert check is not None
    flows = {m.pump_id: m.flow for m in check.members}
    agrees = _within(check.flow, duty.flow) and all(
        _within(flows.get(m.pump_id), m.flow) for m in duty.members
    )
    if check.agrees != agrees:
        problems.append(f"(d) agrees {check.agrees}, recomputed {agrees}: {check.message}")
    if [m.pump_id for m in check.members] != [m.pump_id for m in duty.members]:
        problems.append(f"(d) check members {[m.pump_id for m in check.members]}")
    marked = [p for p in curve.points if p.is_duty]
    closed_alone: set[str] = set()
    if len(marked) == 1:
        point = marked[0]
        if check.flow != point.flow:
            problems.append(f"(d) check flow {check.flow!r}, the duty point's {point.flow!r}")
        if point.converged:
            got = [(m.pump_id, m.flow) for m in check.members]
            want = [(m.pump_id, m.flow) for m in point.members]
            if got != want:
                problems.append(f"(d) check members {got}, the duty point's {want}")
            closed_alone = {m.pump_id for m in point.members if m.status != "running"}
    rec.counts["converged_station"] += 1
    if not check.agrees:
        # the solve holds a member running that the station alone at the duty's rise has
        # closed: D13's another steady state by construction (CLAUDE.md D9 as of 1.6.5)
        held = [h for pid, h in held_in_solve(built, duty.members).items() if pid in closed_alone]
        if held:
            rec.counts["duty_disagrees_held"] += 1
            rec.notes.append(
                f"duty check disagrees where the solve holds {'; '.join(held)} running (CLAUDE.md "
                "D9) and the station alone at the duty's rise has it closed (D13, left out of "
                f"the fraction): {check.message}"
            )
        else:
            rec.counts["duty_disagrees"] += 1
            rec.notes.append(f"duty check disagrees: {check.message}")
    return problems


def _points(
    built: BuiltNetwork, graph: Graph, view: View, curve: GroupCurve, rec: CurveRecord
) -> list[str]:
    """(g)."""
    problems: list[str] = []
    arrangement_ = curve.station.arrangement
    members = list(curve.station.members)
    for p in curve.points:
        rec.counts["points"] += 1
        if not p.converged:
            rec.counts["points_not_converged"] += 1
            if p.flow is not None or p.reason is None or p.members:
                problems.append(
                    f"(g) a point at {p.head!r} not converged, with a flow or no reason"
                )
            continue
        if p.flow is None or [m.pump_id for m in p.members] != members or p.reason is not None:
            problems.append(f"(g) a converged point at {p.head!r} without its flow or members")
            continue
        running = [m for m in p.members if m.status == "running"]
        q_scale = max([abs(m.flow) for m in p.members] + [abs(p.flow)])
        slack = continuity_slack(len(view.inside), q_scale)
        if arrangement_ == "parallel":
            total = sum(m.flow for m in running)
            rec.ratio("parallel point sum", p.flow - total, slack)
            if not _close(p.flow, total, slack):
                problems.append(f"(g) at {p.head!r}: flow {p.flow!r}, members' sum {total!r}")
        elif arrangement_ == "series":
            for m in running:
                rec.ratio("series point flow", m.flow - p.flow, slack)
                if not _close(m.flow, p.flow, slack):
                    problems.append(f"(g) at {p.head!r}: {m.pump_id} {m.flow!r}, flow {p.flow!r}")
        for m in p.members:
            if m.status != "running":
                if m.flow != 0.0:
                    problems.append(f"(g) at {p.head!r}: {m.pump_id} {m.status} with a flow")
                continue
            data = built.pumps[m.pump_id]
            regulating = data.control is not None and m.control_state == "active"
            shutoff = data.curve.shutoff_head(m.speed)
            if not regulating and m.head is not None and m.head > shutoff + HTOL:
                problems += _held(built, graph, view, data, p.head, m, shutoff, rec)
            if arrangement_ == "parallel" and p.head > shutoff + HTOL and m.flow > 0.0:
                rec.counts["flow_above_shutoff"] += 1
                rec.notes.append(
                    f"{m.pump_id} passes {m.flow:.6g} m³/s at a rise {p.head:.6g} m above its "
                    f"shutoff head {shutoff:.6g} m (its own head {m.head})"
                )
    return problems


def _held(
    built: BuiltNetwork,
    graph: Graph,
    view: View,
    data: PumpData,
    rise: float,
    m: GroupMemberPoint,
    shutoff: float,
    rec: CurveRecord,
) -> list[str]:
    """(g) for a running member that is not regulating with its head above its shutoff head +
    Htol at the point of ``rise``: a violation unless it may be held (``_held_member``, CLAUDE.md
    D9 as of 1.6.5); a member held is counted and listed, and where its head closed is the rise
    (``closed_head_is_rise``) its hold is verified, or, with the rise above its shutoff head
    (closed, it would stay closed and nothing else would change: a consistent state), is a
    violation."""
    assert m.head is not None
    above = (
        f"(g) at {rise!r}: {m.pump_id} runs at a head {m.head!r} above its shutoff head "
        f"{shutoff!r} + Htol"
    )
    why = _held_member(data, m.speed, m.head, m.flow, shutoff)
    if why is not None:
        return [f"{above}, not held: {why}"]
    peak = _peak_head(data, m.speed)
    rec.counts["held_above_shutoff"] += 1
    numbers = (
        f"{m.pump_id} held running at a rise {rise:.6g} m: head {m.head:.6g} m above s²H₀(0) + "
        f"Htol {shutoff + HTOL:.6g} m, within s²H₀,max + Htol {peak + HTOL:.6g} m, flow "
        f"{m.flow:.6g} m³/s"
    )
    if not closed_head_is_rise(built, graph, view, m.pump_id):
        rec.counts["held_above_shutoff: not verified"] += 1
        rec.notes.append(
            f"{numbers}; not verified (closed, its head is not the rise: a way it shares, or "
            "not on pipes and ideal junctions alone)"
        )
        return []
    if rise > shutoff + ROUTE_TOL:
        return [
            f"{above}, held within its curve's highest point {peak!r} + Htol, but closed its "
            f"head is the rise, above its shutoff head: its rule keeps it closed with every "
            "other element as solved, a consistent state, where CLAUDE.md D9 holds none"
        ]
    rec.counts["held_above_shutoff: verified"] += 1
    rec.notes.append(
        f"{numbers}; verified: closed, its head is the rise {rise:.6g} m <= s²H₀(0) "
        f"{shutoff:.6g} m, so its rule re-opens it, and running, EPANET 2.2's closes it: no "
        "consistent state"
    )
    return []


def _grid(
    project: Project, built: BuiltNetwork, st: Structure, view: View, curve: GroupCurve
) -> list[str]:
    """(h)."""
    problems: list[str] = []
    duty, rng = curve.duty, curve.head_range
    assert duty is not None
    if rng is None:
        return ["(h) a converged curve without a head range"]
    on = {c.id: c.status == "on" for c in project.components if isinstance(c, Pump)}

    def shutoff(pid: str) -> float:
        data = built.pumps[pid]
        return data.curve.shutoff_head(data.component.speed) if on[pid] else 0.0

    every = ways(st, view.s, view.d)
    forward_only = [w for w in every if all(f for _, f in w)]
    ends = {m: (p, q) for m, p, q in st.edges}

    def along(way: list[tuple[str, bool]]) -> float:
        # the members passed forward, and those whose two ends lie in a part the way passes
        at, parts = st.part[view.s], {st.part[view.s]}
        for m, forward in way:
            at = ends[m][1] if forward else ends[m][0]
            parts.add(at)
        beside = [m for m, p, q in st.edges if p == q and p in parts]
        return sum(shutoff(m) for m, f in way if f) + sum(shutoff(m) for m in beside)

    highs = {
        max(duty.head, max((along(w) for w in ws), default=0.0)) for ws in (every, forward_only)
    }
    oriented = only_against(st, view.s, view.d) or only_against(st, view.d, view.s)
    if not oriented:
        # no member faces only one way (S and D joined inside): the API bounds the rise by
        # every member's shutoff head added up
        highs.add(max(duty.head, sum(shutoff(m) for m in curve.station.members)))
    low = min(0.0, duty.head)
    if rng.min != low:
        problems.append(f"(h) head range min {rng.min!r}, min(0, rise) {low!r}")
    if all(high > low for high in highs) and not any(
        _close(rng.max, high, EXACT_RTOL * max(1.0, abs(high))) for high in highs
    ):
        problems.append(f"(h) head range max {rng.max!r}, recomputed {sorted(highs)!r}")
    heads = [p.head for p in curve.points]
    if heads != sorted(heads):
        problems.append("(h) points not in rise order")
    marked = [p for p in curve.points if p.is_duty]
    if len(marked) != 1 or marked[0].head != duty.head:
        problems.append(f"(h) {len(marked)} points marked isDuty for the rise {duty.head!r}")
    span = rng.max - rng.min
    grid = [rng.min + span * i / (NUM_POINTS - 1) for i in range(NUM_POINTS)]
    # every grid rise is one point's, the duty's point standing for one it equals
    others = sorted(p.head for p in curve.points if not p.is_duty)
    hits = [[h for h in others if abs(h - g) <= 1e-9 * span] for g in grid]
    missing = [g for g, hit in zip(grid, hits, strict=True) if len(hit) != 1]
    if len(others) == NUM_POINTS:
        bad = missing
    elif len(others) == NUM_POINTS - 1 and len(missing) == 1:
        bad = [] if abs(missing[0] - duty.head) <= 1e-9 * span else missing
    else:
        bad = missing or others
    if bad or len({h for hit in hits for h in hit}) != len(others):
        problems.append(
            f"(h) rises {heads} are not the {NUM_POINTS} even rises of {rng.min!r} to "
            f"{rng.max!r} and the duty's {duty.head!r}"
        )
    return problems


# --------------------------------------------------------------------------- system curves


def even_flows(low: float, high: float, count: int) -> list[float]:
    """``count`` evenly spaced flows from ``low`` to ``high`` inclusive (D10's grid)."""
    return [float(q) for q in np.linspace(low, high, count)]


def expected_flow_max(
    project: Project, members: Sequence[str], duty_flow: float, group: GroupCurve | None
) -> tuple[float, str]:
    """The default flowMax of curve 'system' by the contract, and the rule that gave it: 'group
    curve' (1.2 × the largest of Q_st and ``group``'s point flows), 'duty' (an active PRV or PSV
    inside: no group curve, Q_st alone) or 'fallback' (none above ``RANGE_FLOOR``: 1.2 × each
    member's curve's last data flow × its speed, added up)."""
    flows = [duty_flow]
    if group is not None:
        flows += [p.flow for p in group.points if p.flow is not None]
    largest = max(flows)
    if largest > RANGE_FLOOR:
        return RANGE_FACTOR * largest, "group curve" if group is not None else "duty"
    curves = {c.id: c for c in project.pump_library}
    pumps = {c.id: c for c in project.components if isinstance(c, Pump)}
    total = math.fsum(curves[pumps[m].curve_id].points[-1].flow * pumps[m].speed for m in members)
    return RANGE_FACTOR * total, "fallback"


def _point_problems(p: PumpGroupSystemPoint, label: str) -> list[str]:
    """(t1) for one point: a rise exactly when no reason, converged and no message; then every
    reason field empty, else one of D10's codes; and the station's words."""
    problems: list[str] = []
    at = f"{label} at {p.flow!r}"
    rise = p.head is not None
    if p.converged != rise or (p.reason is None) != rise or (p.message == "") != rise:
        problems.append(
            f"{at}: rise {p.head!r}, converged {p.converged}, reason {p.reason}, message "
            f"{p.message!r}"
        )
    if rise:
        filled = [f for f in REASON_FIELDS if getattr(p, f) not in (None, [])]
        if filled or (p.head is not None and not math.isfinite(p.head)):
            problems.append(f"{at}: a rise {p.head!r} with reason fields {filled}")
    elif p.reason not in SYSTEM_REASONS:
        problems.append(f"{at}: reason {p.reason!r} is none of D10's")
    if PUMP_WORDS.search(p.message):
        problems.append(f"{at}: a pump's words in {p.message!r}")
    return problems


def system_problems(
    curve: GroupCurve,
    station: Station,
    *,
    flow_min: float,
    flow_max: float,
    exact: bool,
    num_points: int,
    label: str,
    case: Callable[[], SolvedState] | None = None,
    project: Project | None = None,
    read: bool = False,
) -> CurveRecord:
    """(t1) for one response of curve 'system': ``station`` is find_station's; ``flow_min`` and
    ``flow_max`` the range expected (``exact``: given in the request, else recomputed and
    compared to ``EXACT_RTOL``); ``label`` names the check that asked for the curve; ``case``
    gives the case's own solve and ``project`` the project (read only to explain a disagreeing
    system duty check); ``read``: this module's reading orients the station (``oriented_here``),
    so its S is not set by the duty's flow."""
    rec = CurveRecord()
    if curve.station != station and (
        station.oriented or read or curve.station != station.swapped()
    ):
        rec.problems.append(f"{label} the system curve's station is not find_station's")
        return rec
    if curve.points or curve.head_range is not None or curve.duty_check is not None:
        rec.problems.append(f"{label} curve 'system' with group-curve points, range or check")
    duty = curve.duty
    if duty is None:
        rec.counts["system_no_duty"] += 1
        if (
            curve.system_points
            or curve.system_duty_check is not None
            or curve.flow_range is not None
            or not curve.message
        ):
            rec.problems.append(f"{label} no duty, but points, a check or a range (or no message)")
        return rec
    rec.counts["system_curves"] += 1
    rng = curve.flow_range
    if rng is None or not curve.converged:
        rec.problems.append(f"{label} a duty, but no flow range or not converged")
        return rec
    same = rng.max == flow_max or (
        not exact and _close(rng.max, flow_max, EXACT_RTOL * abs(flow_max))
    )
    if rng.min != flow_min or not same or rng.unit != "m³/s":
        rec.problems.append(
            f"{label} flow range [{rng.min!r}, {rng.max!r}], expected [{flow_min!r}, {flow_max!r}]"
        )
    points = curve.system_points
    flows = [p.flow for p in points]
    if any(b <= a for a, b in itertools.pairwise(flows)):
        rec.problems.append(f"{label} points not in increasing flow: {flows}")
    q = duty.flow
    inside = rng.min <= q <= rng.max
    marked = [p for p in points if p.is_duty]
    if inside:
        if len(marked) != 1 or marked[0].flow != q:
            rec.problems.append(
                f"{label} {len(marked)} points marked isDuty "
                f"({[p.flow for p in marked]}) for the duty's flow {q!r}"
            )
    else:
        rec.counts["duty_outside_range"] += 1
        if marked:
            rec.problems.append(
                f"{label} the duty's flow {q!r} lies outside the range, but "
                f"{[p.flow for p in marked]} are marked isDuty"
            )
    grid = even_flows(rng.min, rng.max, num_points)
    others = sorted(p.flow for p in points if not p.is_duty)
    if others != [g for g in grid if not (inside and g == q)]:
        rec.problems.append(
            f"{label} flows {flows} are not the {num_points} even flows of {rng.min!r} to "
            f"{rng.max!r} and the duty's {q!r}"
        )
    for p in points:
        rec.problems += _point_problems(p, label)
        rec.counts[f"point:{p.reason or 'rise'}"] += 1
    at = marked[0] if inside and len(marked) == 1 else None
    check = curve.system_duty_check
    if not inside and check is not None and check.head is None and project is not None:
        at = duty_point(project, curve, duty, rng.min, rng.max, num_points)
        found = "its point requested again" if at is not None else "requested again, another duty"
        rec.counts[f"duty_outside_range: {found}"] += 1
    rec.problems += _system_duty_check(curve, duty, at, label, rec, case, project)
    return rec


def duty_point(
    project: Project,
    curve: GroupCurve,
    duty: PumpGroupDuty,
    flow_min: float,
    flow_max: float,
    num_points: int,
) -> PumpGroupSystemPoint | None:
    """(t1), C2: the duty's own point where its flow lies outside the response's range
    [``flow_min``, ``flow_max``]. The API solves that point whatever the range
    (``pump_groups.group_system_curve``: the duty's flow forced, warm from the case's own solve)
    and checks the duty against it, so its check can agree on a vertical part (head null) whose
    point the response leaves out (the review of 2026-11-26, AC-2). The same station's group
    system curve is requested again on a range reaching the duty's flow, and its point marked
    ``isDuty`` is returned when that curve's duty is this one (else None)."""
    q = duty.flow
    again = group_system_curve(
        project,
        list(curve.station.members),
        flow_min=min(flow_min, q),
        flow_max=max(flow_max, q),
        num_points=num_points,
    )
    if again.duty != duty:
        return None
    marked = [p for p in again.system_points if p.is_duty]
    return marked[0] if len(marked) == 1 and marked[0].flow == q else None


def _system_duty_check(
    curve: GroupCurve,
    duty: PumpGroupDuty,
    at: PumpGroupSystemPoint | None,
    label: str,
    rec: CurveRecord,
    case: Callable[[], SolvedState] | None,
    project: Project | None = None,
) -> list[str]:
    """(t1): the system duty check recomputed (a rise against the duty's, or the rises a vertical
    part holds, ``on_vertical``); a disagreement explained by the duty's flow
    having no rise, by zero station flow, by a control kept at its switch whose segment of
    rises reaches the duty's (``kept_switch``), by a control in series at its switch, or by the
    rest having no rise when solved once warm from the case's own solve (``warm_without_rise``:
    the rise reported is then the state D10's rule finds from another start), the D13 message
    each time, is counted and listed, any other is a violation. A check worded as kept
    (``KEPT_SWITCH``) that ``kept_switch`` does not confirm is a violation, explained by no
    other category (the review of B-engine, F9)."""
    check = curve.system_duty_check
    if check is None:
        return [f"{label} a duty, but no system duty check"]
    problems: list[str] = []
    if at is not None and check.head != at.head:
        problems.append(
            f"{label} the system duty check's rise {check.head!r}, the duty point's {at.head!r}"
        )
    allowance = max(DUTY_RTOL * abs(duty.head), HEAD_FLOOR)
    vertical = on_vertical(at, duty.head, allowance)
    agrees = (
        abs(check.head - duty.head) <= allowance if check.head is not None else vertical is True
    )
    if check.agrees != agrees:
        return [
            *problems,
            f"{label} systemDutyCheck agrees {check.agrees}, recomputed {agrees}: {check.message}",
        ]
    where = f"Q_st {duty.flow:.6g} m³/s, rise {duty.head:.6g} m"
    if check.head is not None and agrees:
        rec.counts["system_agrees"] += 1
        rec.most("|H_sys(Q_st) - rise|, m", abs(check.head - duty.head))
    elif agrees:
        # C2: the duty's rise is one of those the vertical part holds (head null).
        assert at is not None
        assert at.open_head is not None
        rec.counts["system_agrees_vertical"] += 1
        rec.most("rise past the vertical part's foot, m", abs(duty.head - at.open_head))
    elif vertical is False:
        rec.counts["system_disagrees: the rise on the other side of the vertical part"] += 1
        rec.notes.append(
            "system duty check where the duty's rise is not on the vertical part's side "
            f"({where}): {check.message}"
        )
    elif check.head is None:
        why = at.reason if at is not None else "the duty's flow outside the range"
        rec.counts[f"system_disagrees: no rise ({why})"] += 1
        rec.notes.append(f"system duty check without a rise ({why}; {where}): {check.message}")
    elif not any(words in check.message for words in D13_WORDS):
        # D13's words, not its citation (pumps-results-layout.md §9 A1): a rise that disagrees
        # comes with one of two messages, "another steady state" or "more than one steady state".
        problems.append(f"{label} the system duty check disagrees, without D13's words: {check}")
    elif abs(duty.flow) <= DUTY_FLOOR:
        rec.counts["system_disagrees: zero station flow"] += 1
        rec.notes.append(
            f"system duty check at zero station flow (D13; {where}): H_sys(Q_st) {check.head:.6g} m"
        )
    elif case is not None and (
        kept := kept_switch(case(), curve.station, check.message, check.head, duty.head)
    ):
        rec.counts["system_disagrees: a control kept at its switch, another steady state"] += 1
        rec.notes.append(
            f"system duty check where {kept}, active in the case, is open at its switch at the "
            "curve's rise, and the solve's rise is another steady state "
            f"(solver-limits.md §6.1 B2-5; D13; {where}): H_sys(Q_st) {check.head:.6g} m"
        )
    elif KEPT_SWITCH.search(check.message) is not None:
        # Kept words claim a second state only ``kept_switch`` confirms (the review of B-engine,
        # F9): unconfirmed, no other category explains them.
        problems.append(
            f"{label} the system duty check disagrees, its kept words not confirmed ({where}): "
            f"{check.message}"
        )
    elif case is not None and (controls := at_switch(case(), curve.station, duty.flow)):
        rec.counts["system_disagrees: a control in series at its switch"] += 1
        rec.notes.append(
            f"system duty check where {', '.join(controls)}, active in the case, carr"
            f"{'ies' if len(controls) == 1 else 'y'} the station's whole flow, so at Q_st "
            f"{'it is' if len(controls) == 1 else 'they are'} at the switch and the rest holds "
            f"other rises too (D13; {where}): H_sys(Q_st) {check.head:.6g} m"
        )
    elif project is not None and (why := warm_without_rise(project, curve.station, duty.flow)):
        rec.counts["system_disagrees: no rise warm from the case, another start's state"] += 1
        rec.notes.append(
            f"system duty check where the rest, solved once warm from the case's solve, has no "
            f"rise ({why[:160]}), so the rise reported is the state D10's rule finds from another "
            f"start (D13; {where}): H_sys(Q_st) {check.head:.6g} m"
        )
    else:
        problems.append(f"{label} the system duty check disagrees ({where}): {check.message}")
    return problems


def on_vertical(at: PumpGroupSystemPoint | None, rise: float, allowance: float) -> bool | None:
    """(t1), C2 (docs/proposals/open-defects-2.md §3): whether the duty's ``rise`` is one of the
    rises the group system curve's vertical part holds at the duty's point ``at``, a control valve
    at its switch (``valve_at_switch`` with a finite ``openHead`` and a bound, D10): on the bound's
    side of ``openHead`` within ``allowance``; any rise with 'both'. None where ``at`` states no
    vertical part (no point, a rise, another reason, no finite openHead or no bound)."""
    if at is None or at.head is not None or at.reason != "valve_at_switch":
        return None
    if at.open_head is None or not math.isfinite(at.open_head):
        return None
    if at.open_head_bound == "lower":
        return rise >= at.open_head - allowance
    if at.open_head_bound == "upper":
        return rise <= at.open_head + allowance
    if at.open_head_bound == "both":  # every rise holds (solver-limits.md §6.2 B1-2, B1-4)
        return True
    return None


def warm_without_rise(project: Project, station: Station, flow: float) -> str | None:
    """Why the rest of the network, with the station's flow forced from S to D and solved once
    warm from the case's own solve (no retry: the first start of D10's rule), has no rise at
    ``flow``; None when it has one. Without a rise there (the station alone sets the level, as
    when it alone feeds an assigned flow), D10's rule (owner, 2026-10-23) reports the first rise
    another start finds: another steady state (D13). With one, that rise is the one reported,
    and a disagreement with the duty is not explained by this."""
    fluid = fluid_properties(project.fluid)
    options = project.settings.solver_options
    tol, iters = options.tolerance, options.max_iterations
    case = run_outer_loop(build_network(project, fluid), tolerance=tol, max_iterations=iters)
    view, forced = system_network(build_network(project, fluid), station)
    gga = dataclasses.replace(case.gga, flows=np.append(case.gga.flows, flow))
    outer = run_outer_loop(
        view,
        tolerance=tol,
        max_iterations=iters,
        forced_links=forced.links(flow),
        warm=dataclasses.replace(case, gga=gga),
    )
    if not outer.converged:
        return f"not converged: {outer.message}"
    net, gga_out = view.network, outer.gga
    s, d = net.node_index[forced.suction], net.node_index[forced.discharge]
    floating = {v: i for i, nodes in enumerate(gga_out.floating_sections) for v in nodes}
    if forced.link_index in gga_out.starved_links:
        return "the forced flow passes nowhere"
    if not (math.isfinite(gga_out.heads[s]) and math.isfinite(gga_out.heads[d])):
        return "a side closed off"
    if floating.get(s) != floating.get(d):
        return "a side on a free level"
    return None


KEPT_SWITCH = re.compile(
    r" with (?:PRV|PSV|FCV) '([^']+)' open at its switch, against the solve's [^:]*: a control "
    r"at its switch: the solve's rise lies (above|below) the curve's, where the valve"
)
"""The words of a system duty check whose duty's point keeps its rise with a control valve open
at its switch (``pump_groups``, solver-limits.md §6.1 B2-5): the valve and the side the duty
lies on."""


def kept_switch(
    state: SolvedState, station: Station, message: str, rise: float, duty: float
) -> str | None:
    """(t1): the control valve a system duty check says the duty's point keeps open at its
    switch, the ``duty``'s rise lying beyond the curve's ``rise`` on the side the words say
    (``KEPT_SWITCH``), where this module confirms it: a PRV, PSV or FCV outside ``station`` that
    the case's solve has active (regulating at the duty's rise, so throttled there, where the
    curve's point has it open: two steady states at one flow, D13), the duty's rise lying on
    that side of the curve's. None otherwise."""
    found = KEPT_SWITCH.search(message)
    if found is None:
        return None
    vid, side = found.group(1), found.group(2)
    result = state.valve_results.get(vid)
    if vid in station.interior_component_ids or result is None:
        return None
    if result.valve_type not in ("prv", "psv", "fcv") or result.state != "active":
        return None
    return vid if (duty > rise if side == "above" else duty < rise) else None


def at_switch(state: SolvedState, station: Station, flow: float) -> list[str]:
    """The controls outside ``station`` that the case's solve has regulating (a PRV, PSV or FCV
    'active', a speed-controlled pump holding its setpoint) and that carry the station's whole
    flow (within 0.5 % or 1e-6 m³/s): in series with it, so at that flow each sits at its switch
    and the rest has a steady state at every rise beyond the one with it open (D10's
    valve_at_switch; for a pump, two flow controls in series, D11)."""
    inside = set(station.interior_component_ids)
    valves = [
        vid
        for vid, vr in state.valve_results.items()
        if vid not in inside and vr.state == "active" and _within(abs(vr.flow), abs(flow))
    ]
    pumps = [
        pid
        for pid, pr in state.pump_results.items()
        if pid not in inside
        and pr.control is not None
        and pr.control.state == "active"
        and _within(pr.operating_flow, abs(flow))
    ]
    return valves + pumps


def edited_members(project: Project, members: Sequence[str], change: str) -> Project | None:
    """(t2): the project with every member off ('off') or at another speed ('speed': 0.8 × its
    speed, or halfway to a speed-controlled member's minimum speed when 0.8 × is not above it);
    None when the model refuses the edit."""
    data = project.model_dump(mode="json", by_alias=True, exclude_unset=True)
    pumps = {c.id: c for c in project.components if isinstance(c, Pump)}
    for comp in data["components"]:
        if comp["id"] not in members:
            continue
        if change == "off":
            comp["status"] = "off"
            continue
        pump = pumps[comp["id"]]
        low = pump.control.min_speed if pump.control is not None else 0.0
        speed = 0.8 * pump.speed
        comp["speed"] = speed if speed > low else 0.5 * (pump.speed + low)
    try:
        return Project.model_validate(data)
    except ValidationError:
        return None


def invariance_problems(
    base: GroupCurve, other: GroupCurve, change: str, num_points: int, read: bool = False
) -> CurveRecord:
    """(t2): ``other`` (the group with its members edited by ``change``, on the base's flows)
    against ``base`` at every grid flow neither duty stands for: every field equal. ``read``:
    this module's reading orients the station (``oriented_here``), whose S then no edit of the
    members moves."""
    rec = CurveRecord()
    label = f"(t2) {change}:"
    if base.duty is None or base.flow_range is None:
        return rec
    if other.duty is None:
        rec.counts["invariance_no_duty"] += 1
        return rec
    if (other.station.inlet, other.station.outlet) != (base.station.inlet, base.station.outlet):
        if read:
            rec.problems.append(f"{label} the station is read, but the edited case swaps S and D")
            return rec
        rec.counts["invariance_swapped"] += 1
        return rec
    if other.flow_range != base.flow_range:
        rec.problems.append(f"{label} flow range {other.flow_range}, the base's {base.flow_range}")
        return rec
    rec.counts["invariance_curves"] += 1
    duties = {p.flow for p in [*base.system_points, *other.system_points] if p.is_duty}
    mine = {p.flow: p for p in base.system_points if not p.is_duty}
    theirs = {p.flow: p for p in other.system_points if not p.is_duty}
    for q in even_flows(base.flow_range.min, base.flow_range.max, num_points):
        if q in duties:
            rec.counts["invariance_duty_flow"] += 1
            continue
        a, b = mine.get(q), theirs.get(q)
        if a is None or b is None:
            rec.problems.append(f"{label} no point at the grid flow {q!r}")
            continue
        rec.counts["invariance_points"] += 1
        if a.head != b.head or a.reason != b.reason:
            rec.problems.append(
                f"{label} at {q!r}: rise {b.head!r} ({b.reason}), the base's {a.head!r} "
                f"({a.reason})"
            )
            continue
        da, db = a.model_dump(), b.model_dump()
        differ = sorted(k for k in da if da[k] != db[k])
        if differ:
            rec.problems.append(
                f"{label} at {q!r}: "
                + "; ".join(f"{k} {db[k]!r}, the base's {da[k]!r}" for k in differ)
            )
    return rec


def one_station_problems(built: BuiltNetwork, pump: str, station: Station) -> list[str]:
    """(t3): ``station`` is exactly ``pump`` alone between its own suction and discharge."""
    data = built.pumps[pump]
    index = built.network.node_index
    want: dict[str, Any] = {
        "members": (pump,),
        "inlet": (index[data.suction],),
        "outlet": (index[data.discharge],),
        "inlet_port": StationPort(component_id=pump, port_id="suction"),
        "outlet_port": StationPort(component_id=pump, port_id="discharge"),
        "interior_links": frozenset({data.link_index}),
        "arrangement": "parallel",
        "oriented": True,
        "interior_component_ids": (pump,),
        "interior_connection_ids": (),
    }
    return [
        f"(t3) {pump} alone: {k} {getattr(station, k)!r}, expected {v!r}"
        for k, v in want.items()
        if getattr(station, k) != v
    ]


def in_station_words(message: str) -> str:
    """D10's message of a pump's point with the pump's words for itself put in a station's (t3):
    only the forced pump is 'the pump' (another is "pump 'id'", and 'a pump' in a rule), and
    'suction' and 'discharge' are its sides; a valve's inlet and outlet are left as they are."""
    m = re.sub(r"\bthe pump\b", "the station", message)
    m = re.sub(r"\bsuction\b", "inlet", m)
    m = re.sub(r"\bdischarge\b", "outlet", m)
    return m.replace("the head across", "the rise across")


def controls_named(message: str, pump: str, station: bool) -> str:
    """A not_converged message with the forced element named by the pump's id (the outer loop
    names a station's virtual link 'station <pump>') and the controls whose pressure is
    undetermined listed in sorted order (it lists the virtual link last)."""
    if station:
        message = message.replace(f"station {pump}", pump)
    return re.sub(
        r"(between controls )(.+?)( is undetermined)",
        lambda mo: mo.group(1) + ", ".join(sorted(mo.group(2).split(", "))) + mo.group(3),
        message,
    )


def one_member_problems(pump: str, group: GroupCurve, own: SystemCurve) -> CurveRecord:
    """(t3): the station of ``pump`` alone (``group``) against the pump's own /system-curve
    (``own``) at every grid flow; the flow the duty stands for is compared within D6 only."""
    rec = CurveRecord()
    if group.duty is None:
        cause = (
            "case not converged"
            if not group.converged
            else "floating"
            if "UNDETERMINED_PRESSURE" in group.message
            else "closed off"
        )
        rec.counts[f"one_no_duty: {cause}"] += 1
        return rec
    rec.counts["one_compared"] += 1
    points = {p.flow: p for p in group.system_points}
    for op in own.points:
        gp = points.get(op.flow)
        if gp is None:
            rec.problems.append(f"(t3) {pump} alone: no point at /system-curve's {op.flow!r}")
            continue
        r = op.reason
        code = r.code if r is not None else None
        if gp.is_duty:
            close = (
                gp.head is not None
                and op.head is not None
                and abs(gp.head - op.head) <= max(DUTY_RTOL * abs(op.head), HEAD_FLOOR)
            )
            if gp.head == op.head and gp.reason == code:
                rec.counts["one_duty_flow: equal"] += 1
            elif close and gp.head is not None and op.head is not None:
                rec.counts["one_duty_flow: within D6"] += 1
                rec.most(
                    "one-member |rise - /system-curve's| at the duty's flow, m",
                    abs(gp.head - op.head),
                )
            else:
                rec.counts["one_duty_flow: another state"] += 1
                rec.notes.append(
                    f"{pump} alone at the duty's flow {op.flow!r}: the duty's solve gives "
                    f"{gp.head!r} ({gp.reason}), /system-curve {op.head!r} ({code})"
                )
            continue
        want: dict[str, Any] = {"head": op.head, "converged": op.converged, "reason": code}
        for f in REASON_FIELDS:
            value = getattr(r, f) if r is not None else None
            if f in ("component_ids", "assigned_flow_node_ids", "starts_tried"):
                value = list(value or ())
            want[f] = value
        got = {k: getattr(gp, k) for k in want}
        differ = [k for k in want if got[k] != want[k]]
        if differ:
            rec.problems.append(
                f"(t3) {pump} alone at {op.flow!r}: "
                + "; ".join(f"{k} {got[k]!r}, /system-curve {want[k]!r}" for k in differ)
            )
        rec.counts["one_points"] += 1
        rec.counts[f"one_point:{code or 'rise'}"] += 1
        expected, message = in_station_words(op.message), gp.message
        if code == "not_converged":
            expected = controls_named(expected, pump, station=False)
            message = controls_named(message, pump, station=True)
        if message != expected:
            rec.problems.append(
                f"(t3) {pump} alone at {op.flow!r} ({code}): message {gp.message!r}; "
                f"/system-curve's in a station's words {expected!r}"
            )
        elif code is not None:
            rec.counts["one_messages"] += 1
    return rec


def _over_budget(rec: dict[str, Any], keys: Iterable[str], what: str) -> list[str]:
    """(t4): each timing of ``keys`` (seconds, or lists of them) within ``BUDGET``."""
    out = []
    for key in keys:
        values = rec.get(key, [])
        for t in values if isinstance(values, list) else [values]:
            if t > BUDGET:
                out.append(f"(t4) {what} took {t:.1f} s, over the {BUDGET:.0f} s budget")
    return out


def system_checks(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    members: tuple[str, ...],
    api: Station | None,
    error: NotAStationError | None,
    mine: Found | None,
    curve: GroupCurve | None,
    rec: dict[str, Any],
    state: SolvedState,
) -> CurveRecord:
    """(t1), (t2) and (t4) for one group: ``find_station`` without the PRESSURE_CONTROL_INSIDE
    rule against ``find_station`` with it (``api`` or ``error``; ``mine`` the second finder's
    station, None when it found none or was skipped), then the group system curve and its
    invariance. ``curve``: the group curve at ``NUM_POINTS`` rises, when computed."""
    out = CurveRecord()
    station: Station | None
    try:
        station, refusal = find_station(project, built, members, pressure_controls=False), None
    except NotAStationError as ex:
        station, refusal = None, ex
    outcome = bypass_outcome(graph, members, station, refusal, mine)
    if outcome is not None:
        rec["bypass"], rec["bypass_ways"] = outcome
    if api is not None:
        if station != api:
            out.problems.append(
                "(t1) find_station without the PRV/PSV rule does not give its station: "
                + (f"refused {[i.code for i in refusal.issues]}" if refusal else f"{station}")
            )
            return out
    else:
        assert error is not None
        rest = [(i.code, list(i.component_ids)) for i in error.issues]
        rest = [(code, ids) for code, ids in rest if code != "PRESSURE_CONTROL_INSIDE"]
        if rest:
            found = (
                None
                if refusal is None
                else [(i.code, list(i.component_ids)) for i in refusal.issues]
            )
            if found != rest:
                out.problems.append(
                    f"(t1) without the PRV/PSV rule {'accepted' if found is None else found}; "
                    f"expected the refusal less PRESSURE_CONTROL_INSIDE: {rest}"
                )
            return out
        if station is None:
            assert refusal is not None
            out.problems.append(
                "(t1) refused for PRESSURE_CONTROL_INSIDE alone, but refused without the rule "
                f"too: {[(i.code, i.component_ids) for i in refusal.issues]}"
            )
            return out
        out.counts["system_pressure_control_inside"] += 1
        if mine is not None:
            out.problems += [
                f"{p} (without the PRV/PSV rule)"
                for p in station_problems(project, built, graph, station, mine)
            ]
        if out.problems:
            return out
    rec["system_arrangement"] = station.arrangement
    group = None
    if api is not None:
        group = curve if curve is not None and NUM_POINTS == SYSTEM_POINTS else None
        group = group or group_curve(project, list(members), num_points=SYSTEM_POINTS)
    t = time.perf_counter()
    sc = group_system_curve(project, list(members), num_points=SYSTEM_POINTS)
    rec["t_system"] = time.perf_counter() - t
    flow_max = math.nan
    if sc.duty is not None:
        flow_max, rule = expected_flow_max(project, members, sc.duty.flow, group)
        out.counts[f"default_range: {rule}"] += 1
    read = oriented_here(graph, station)
    out.merge(
        system_problems(
            sc,
            station,
            flow_min=min(0.0, sc.duty.flow) if sc.duty is not None else 0.0,
            flow_max=flow_max,
            exact=False,
            num_points=SYSTEM_POINTS,
            label="(t1)",
            case=lambda: state,
            project=project,
            read=read,
        )
    )
    if group is not None and (
        sc.duty != group.duty
        or sc.converged != group.converged
        or sc.message != group.message
        or sc.station != group.station
    ):
        out.problems.append(
            "(t1) the system curve's station, duty, converged or message is not the group curve's"
        )
    out.problems += _over_budget(rec, ["t_system"], "the group system curve")
    if sc.duty is None or sc.flow_range is None or out.problems:
        return out
    for change in ("off", "speed"):
        edited = edited_members(project, members, change)
        if edited is None:
            out.counts[f"invariance_invalid: {change}"] += 1
            continue
        t = time.perf_counter()
        try:
            other = group_system_curve(
                edited,
                list(members),
                flow_min=sc.flow_range.min,
                flow_max=sc.flow_range.max,
                num_points=SYSTEM_POINTS,
            )
        except TopologyError:
            out.counts[f"invariance_invalid: {change}"] += 1
            continue
        except NotAStationError as ex:
            out.problems.append(f"(t2) {change}: the edited group is refused: {ex}")
            continue
        rec.setdefault("t_invariance", []).append(time.perf_counter() - t)
        out.merge(invariance_problems(sc, other, change, SYSTEM_POINTS, read))
    out.problems += _over_budget(rec, ["t_invariance"], "an invariance curve")
    return out


def check_one(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    pump: str,
    case: Callable[[], SolvedState],
) -> dict[str, Any]:
    """(t3), (t4): the record of ``pump`` alone; ``case`` gives the case's own solve."""
    rec: dict[str, Any] = {"pump": pump, "violations": []}
    violations: list[str] = rec["violations"]
    counts: Counter[str] = Counter()
    try:
        station = find_station(project, built, [pump])
    except NotAStationError as error:
        rec["outcome"] = "refused"
        rec["reasons"] = sorted({i.code for i in error.issues})
        mine = second_station(graph, [pump])
        if isinstance(mine, Skipped):
            counts["one_refusal_unchecked"] += 1
        else:
            found = refusal_problems(project, built, graph, [pump], error, mine, counts)
            violations += [f"(t3) {pump} alone: {v}" for v in found]
        rec["counts"] = dict(counts)
        return rec
    rec["outcome"] = "station"
    violations += one_station_problems(built, pump, station)
    flow_max = default_flow_max(built, pump)
    t = time.perf_counter()
    group = group_system_curve(
        project, [pump], flow_min=0.0, flow_max=flow_max, num_points=ONE_POINTS
    )
    rec["t_one"] = time.perf_counter() - t
    t = time.perf_counter()
    own = pump_system_curve(project, pump, flow_min=0.0, flow_max=flow_max, num_points=ONE_POINTS)
    rec["t_own"] = time.perf_counter() - t
    checked = system_problems(
        group,
        station,
        flow_min=0.0,
        flow_max=flow_max,
        exact=True,
        num_points=ONE_POINTS,
        label=f"(t3) {pump} alone:",
        case=case,
        project=project,
    )
    checked.merge(one_member_problems(pump, group, own))
    violations += checked.problems
    violations += _over_budget(rec, ["t_one"], f"{pump} alone's system curve")
    violations += _over_budget(rec, ["t_own"], f"{pump}'s /system-curve")
    counts.update(checked.counts)
    rec["counts"] = dict(counts)
    rec["notes"] = checked.notes
    rec["maxima"] = checked.maxima
    return rec


# --------------------------------------------------------------------------- suggestions


def _peers(project: Project) -> dict[tuple[str, str], tuple[str, str]]:
    """(component, port) -> the (component, port) its connection joins it to."""
    peer: dict[tuple[str, str], tuple[str, str]] = {}
    for conn in project.connections:
        a = (conn.from_component_id, conn.from_port_id)
        b = (conn.to_component_id, conn.to_port_id)
        peer[a], peer[b] = b, a
    return peer


def chains(project: Project) -> list[list[tuple[str, bool]]]:
    """Every maximal chain of two-port elements joined by pipes, as [(component id, entered at
    its first port)] along the chain."""
    comps = {c.id: c for c in project.components}
    two = {c.id for c in project.components if isinstance(c, TWO_PORT)}
    peer = _peers(project)

    def ports(cid: str) -> tuple[str, str]:
        p0, p1 = (p.id for p in comps[cid].ports)
        return p0, p1

    done: set[str] = set()
    out: list[list[tuple[str, bool]]] = []
    for start in (c.id for c in project.components if c.id in two):
        if start in done:
            continue
        # back to one end: leave by the first port while a two-port element is there
        cid, entry = start, ports(start)[0]
        visited = {cid}
        while (prev := peer.get((cid, entry))) is not None and prev[0] in two:
            if prev[0] in visited:
                break
            p0, p1 = ports(prev[0])
            cid, entry = prev[0], p1 if prev[1] == p0 else p0
            visited.add(cid)
        chain: list[tuple[str, bool]] = []
        while True:
            done.add(cid)
            p0, p1 = ports(cid)
            chain.append((cid, entry == p0))
            nxt = peer.get((cid, p1 if entry == p0 else p0))
            if nxt is None or nxt[0] not in two or nxt[0] in done:
                break
            cid, entry = nxt
        out.append(chain)
    return out


def suggested_groups(project: Project, pair_cap: int = 400) -> list[tuple[str, ...]]:
    """Groups of the proposal's §4 suggestion rules (module docstring), members in component
    order, without repeats."""
    comps = {c.id: c for c in project.components}
    pumps = {c.id for c in project.components if isinstance(c, Pump)}
    found: list[tuple[str, ...]] = []

    def add(group: Iterable[str]) -> None:
        g = _component_order(project, group)
        if len(g) >= 2 and g not in found:
            found.append(g)

    peer = _peers(project)
    ends_of: list[set[str]] = []
    pump_chains: list[set[str]] = []
    for chain in chains(project):
        add(c for c, first in chain if c in pumps and first)
        add(c for c, first in chain if c in pumps and not first)
        ends: set[str] = set()
        for cid, _ in (chain[0], chain[-1]):
            for port in comps[cid].ports:
                other = peer.get((cid, port.id))
                if other is not None and isinstance(comps[other[0]], JUNCTION):
                    ends.add(other[0])
        ends_of.append(ends)
        if any(c in pumps for c, _ in chain):
            pump_chains.append(ends)
    junctions = {c.id for c in project.components if isinstance(c, JUNCTION)}
    hop: dict[str, set[str]] = defaultdict(set)
    for ends in ends_of:
        for a, b in itertools.combinations(sorted(ends), 2):
            hop[a].add(b)
            hop[b].add(a)
    for conn in project.connections:
        a, b = conn.from_component_id, conn.to_component_id
        if a in junctions and b in junctions and a != b:
            hop[a].add(b)
            hop[b].add(a)
    near: set[str] = set()
    for ends in pump_chains:
        frontier = set(ends)
        near |= frontier
        for _ in range(3):
            frontier = {n for j in frontier for n in hop[j]} - near
            near |= frontier
    neighbours: dict[str, set[str]] = defaultdict(set)
    for conn in project.connections:
        neighbours[conn.from_component_id].add(conn.to_component_id)
        neighbours[conn.to_component_id].add(conn.from_component_id)
    barrier = (Reservoir, IdealReferenceNode, AssignedFlow)
    for j1, j2 in list(itertools.combinations(sorted(near), 2))[:pair_cap]:
        removed = {j1, j2}
        seen = set(removed)
        union: set[str] = set()
        for cid in comps:
            if cid in seen:
                continue
            piece, touches = {cid}, set()
            seen.add(cid)
            queue = deque([cid])
            while queue:
                u = queue.popleft()
                for v in neighbours[u]:
                    if v in removed:
                        touches.add(v)
                    elif v not in seen:
                        seen.add(v)
                        piece.add(v)
                        queue.append(v)
            if touches == removed and not any(isinstance(comps[c], barrier) for c in piece):
                add(pumps & piece)
                union |= pumps & piece
        add(union)
    return found


def groups_of(project: Project) -> tuple[list[tuple[tuple[str, ...], str]], Counter[str]]:
    """(group, 'suggested' or 'pair') to check, suggestions first, at most ``GROUP_CAP``; and
    the counts left out ('capped', 'too_large')."""
    pumps = [c.id for c in project.components if isinstance(c, Pump)]
    left: Counter[str] = Counter()
    out: list[tuple[tuple[str, ...], str]] = []
    for g in suggested_groups(project):
        if len(g) > MAX_GROUP_PUMPS:
            left["too_large"] += 1
        else:
            out.append((g, "suggested"))
    listed = {g for g, _ in out}
    out += [(pair, "pair") for pair in itertools.combinations(pumps, 2) if pair not in listed]
    left["capped"] += max(0, len(out) - GROUP_CAP)
    return out[:GROUP_CAP], left


# --------------------------------------------------------------------------- one project


def check_group(
    project: Project,
    built: BuiltNetwork,
    graph: Graph,
    state: SolvedState,
    members: tuple[str, ...],
    source: str,
) -> dict[str, Any]:
    """The record of one group: the station and group-curve checks, then the group system
    curve's (t1, t2, t4), which run whatever the first found."""
    rec: dict[str, Any] = {"members": list(members), "source": source, "violations": []}
    violations: list[str] = rec["violations"]
    counts: Counter[str] = Counter()
    t = time.perf_counter()
    mine = second_station(graph, members)
    rec["t_second"] = time.perf_counter() - t
    t = time.perf_counter()
    api: Station | None = None
    error: NotAStationError | None = None
    try:
        api = find_station(project, built, members)
    except NotAStationError as ex:
        error = ex
    rec["t_find"] = time.perf_counter() - t
    if isinstance(mine, Skipped):
        rec["skipped"] = mine.region
        mine = None
        skipped = True
    else:
        skipped = False
        if mine is not None:
            rec["live"] = mine.live
            rec["loop"] = mine.loop
            if mine.alternatives:
                counts["ties"] += 1
    curve: GroupCurve | None = None
    if error is not None:
        rec["outcome"] = "refused"
        rec["reasons"] = sorted({i.code for i in error.issues})
        if not skipped:
            found = refusal_problems(project, built, graph, members, error, mine, counts)
            if any(v.startswith("(s1)") for v in found):
                flows = [
                    f"{m} {pr.status} {pr.operating_flow:.6g} m³/s"
                    for m in members
                    if (pr := state.pump_results.get(m)) is not None
                ]
                found = [f"{v}; in the case: {', '.join(flows)}" for v in found]
            violations += found
            if mine is not None and not mine.live:
                rec["dead_end_refused"] = True
    else:
        assert api is not None
        rec["outcome"] = "station"
        rec["arrangement"] = api.arrangement
        view = view_of(graph, api)
        if view is not None:
            st = structure(graph, view, members)
            reading = bypass_reading(graph, view, members, st)
            forward = facing(st, view.s, view.d) if reading is None else reading.forward
            faces = "all" if forward >= set(members) else "some" if forward else "none"
            where = "" if reading is None else " along a bypass"
            rec["oriented"] = f"{api.oriented}, {faces} face S -> D{where}"
        if not skipped:
            if mine is None:
                violations.append(
                    "(s1) find_station accepts a group the definition gives no station"
                )
            else:
                violations += station_problems(project, built, graph, api, mine)
        if not violations:
            t = time.perf_counter()
            curve = group_curve(project, list(members), num_points=NUM_POINTS)
            rec["t_curve"] = time.perf_counter() - t
            checked = curve_problems(project, built, graph, state, api, curve)
            violations += checked.problems
            counts.update(checked.counts)
            rec["notes"] = checked.notes
            rec["ratios"] = checked.ratios
    try:
        system = system_checks(project, built, graph, members, api, error, mine, curve, rec, state)
    except Exception as ex:
        system = CurveRecord(problems=[f"(t1) crash: {ex!r}"])
    violations += system.problems
    counts.update(system.counts)
    rec["notes"] = [*rec.get("notes", []), *system.notes]
    rec["maxima"] = system.maxima
    rec["counts"] = dict(counts)
    return rec


def check(name: str, project: Project, one_member: bool = True) -> dict[str, Any]:
    """The record of one project: every group of two or more pumps (``groups_of``), then, with
    ``one_member``, every pump alone (t3)."""
    record: dict[str, Any] = {"name": name, "profile": profile(name), "groups": [], "pumps": []}
    try:
        built = build_network(project, fluid_properties(project.fluid))
    except TopologyError:
        record["outcome"] = "topology_error"
        return record
    graph = graph_of(built)
    groups, left = groups_of(project)
    record["left_out"] = dict(left)
    solved: list[SolvedState] = []

    def case() -> SolvedState:
        """The case's own solve, once (a project of one pump needs it only to explain a
        disagreeing system duty check)."""
        if not solved:
            solved.append(solve_project(project))
        return solved[0]

    if groups:
        state = case()
        record["converged"] = state.converged
    for members, source in groups:
        try:
            record["groups"].append(check_group(project, built, graph, state, members, source))
        except Exception as ex:
            record["groups"].append(
                {
                    "members": list(members),
                    "source": source,
                    "outcome": "crash",
                    "violations": [f"crash: {ex!r}"],
                }
            )
    for pump in (c.id for c in project.components if isinstance(c, Pump) and one_member):
        try:
            record["pumps"].append(check_one(project, built, graph, pump, case))
        except Exception as ex:
            record["pumps"].append(
                {"pump": pump, "outcome": "crash", "violations": [f"(t3) crash: {ex!r}"]}
            )
    record["outcome"] = "checked"
    return record


# --------------------------------------------------------------------------- the corpus


def run(item: Item, one_member: frozenset[str] | None = None) -> dict[str, Any]:
    """The record of one corpus item; ``one_member``: the projects whose pumps are each checked
    alone (t3), None for every project."""
    name, spec = item
    try:
        project = load(spec)
    except Exception as ex:  # a corpus file that does not load is not a pump-group finding
        return {"name": name, "profile": profile(name), "outcome": "load_error", "error": repr(ex)}
    if not any(isinstance(c, Pump) for c in project.components):
        return {"name": name, "profile": profile(name), "outcome": "no_pumps"}
    t = time.perf_counter()
    try:
        record = check(name, project, one_member is None or name in one_member)
    except Exception as ex:
        record = {
            "name": name,
            "profile": profile(name),
            "outcome": "crash",
            "groups": [{"outcome": "crash", "violations": [f"crash: {ex!r}"]}],
        }
    record["seconds"] = time.perf_counter() - t
    return record


def check_all(
    selection: list[Item], workers: int = 1, one_member: frozenset[str] | None = None
) -> list[dict[str, Any]]:
    """The records of ``selection`` (corpus items), in order; ``one_member`` as ``run``'s."""
    if workers <= 1:
        return [run(item, one_member) for item in selection]
    with Pool(workers) as pool:
        return pool.map(functools.partial(run, one_member=one_member), selection, chunksize=2)


def violations_of(records: list[dict[str, Any]]) -> list[str]:
    """Every violation, '<project> [members]: ...', with the duty-check fraction rule: the
    disagreements where the solve holds a member (``duty_disagrees_held``, module docstring (d))
    are left out of it, their converged stations with them."""
    out: list[str] = []
    converged = disagree = held = 0
    for r in records:
        for g in r.get("groups", []):
            out += [f"{r['name']} {g.get('members')}: {v}" for v in g.get("violations", [])]
            counts = g.get("counts", {})
            converged += counts.get("converged_station", 0)
            disagree += counts.get("duty_disagrees", 0)
            held += counts.get("duty_disagrees_held", 0)
        for p in r.get("pumps", []):
            out += [f"{r['name']} [{p['pump']!r}]: {v}" for v in p.get("violations", [])]
    converged -= held
    if converged and disagree > DUTY_DISAGREE_MAX * converged:
        out.append(
            f"(d) {disagree} of {converged} converged stations' duty checks disagree, more than "
            f"{DUTY_DISAGREE_MAX:.0%} (left out, where the solve holds a member: {held})"
        )
    return out


def _times(values: list[float]) -> str:
    if not values:
        return "none"
    return f"median {statistics.median(values) * 1e3:.1f} ms, max {max(values) * 1e3:.1f} ms"


def _tally(counter: Counter[Any]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(counter.items(), key=str)) or "none"


def summarize(records: list[dict[str, Any]]) -> list[str]:
    """The report's lines (module docstring)."""
    lines = ["projects: " + _tally(Counter(r["outcome"] for r in records))]
    groups = [(r, g) for r in records for g in r.get("groups", [])]
    by_profile: dict[str, Counter[str]] = defaultdict(Counter)
    for r in records:
        if r["outcome"] == "checked":
            tally = by_profile[r["profile"]]
            tally["projects"] += 1
            tally["groups"] += len(r["groups"])
            tally["stations"] += sum(g["outcome"] == "station" for g in r["groups"])
            tally["pumps"] += len(r.get("pumps", []))
    order = (*PROFILES, *sorted(by_profile))
    lines.append(
        "checked by profile: "
        + "; ".join(
            f"{p} {c['projects']} projects, {c['groups']} groups, {c['stations']} stations, "
            f"{c['pumps']} pumps"
            for p, c in sorted(by_profile.items(), key=lambda kv: order.index(kv[0]))
        )
    )
    left: Counter[str] = Counter()
    for r in records:
        left.update(r.get("left_out", {}))
    lines.append(
        f"groups left out: over the cap of {GROUP_CAP} {left['capped']}, suggestions of more "
        f"than {MAX_GROUP_PUMPS} pumps {left['too_large']}"
    )
    lines.append(
        "groups by source and outcome: "
        + _tally(Counter(f"{g.get('source')} {g['outcome']}" for _, g in groups))
    )
    lines.append(
        "stations by arrangement: "
        + _tally(Counter(g["arrangement"] for _, g in groups if g["outcome"] == "station"))
    )
    lines.append(
        "stations oriented: "
        + _tally(Counter(g["oriented"] for _, g in groups if g["outcome"] == "station"))
    )
    lines.append(
        "refusals by reason: "
        + _tally(Counter(code for _, g in groups for code in g.get("reasons", [])))
    )
    lines.append(
        "suggested groups refused, by reason: "
        + _tally(
            Counter(
                code for _, g in groups if g.get("source") == "suggested"
                for code in g.get("reasons", [])
            )
        )
    )  # fmt: skip
    counts: Counter[str] = Counter()
    for _, g in groups:
        counts.update(g.get("counts", {}))
    lines.append(
        f"skipped by the second finder (region above {REGION_CAP} vertices, or above "
        f"{FLOATING_CAP} reaching no barrier): {sum('skipped' in g for _, g in groups)}; "
        f"refusal reasons not checked (region too large with them lifted): "
        f"{counts['reason_unchecked']}; groups with tied smallest stations: {counts['ties']}"
    )
    differs = Counter(
        {k.split(":", 1)[1]: v for k, v in counts.items() if k.startswith("reason_differs:")}
    )
    lines.append(
        "refusals of a live station the definition refuses too, for another reason (refused, "
        f"by API reasons -> the definition's): {counts['reason_differs']}: {_tally(differs)}"
    )
    dead = [(r, g) for r, g in groups if g.get("live") is False]
    lines.append(
        f"dead-end stations by the definition (no flow can pass): {len(dead)}, refused "
        "(NO_SEPARATING_PORTS at one place or NO_WAY_THROUGH) "
        f"{sum(bool(g.get('dead_end_refused')) for _, g in dead)}"
    )
    lines += [f"  {r['name']} {g['members']}: dead end, {g.get('reasons')}" for r, g in dead[:20]]
    lines.append(
        f"curves: {counts['converged_station']} converged stations, {counts['not_converged']} "
        f"cases not converged, {counts['points']} points ({counts['points_not_converged']} not "
        f"converged), duty checks disagreeing {counts['duty_disagrees']} (and, left out of the "
        f"fraction, where the solve holds a member: {counts['duty_disagrees_held']}), members "
        f"held running above their shutoff heads (CLAUDE.md D9) {counts['held_above_shutoff']} "
        f"(verified {counts['held_above_shutoff: verified']}, not verified "
        f"{counts['held_above_shutoff: not verified']}), parallel members with "
        f"flow above their shutoff rise {counts['flow_above_shutoff']}; duties in a floating "
        f"section {counts['floating_duty']} (of which not checkable by a walk "
        f"{counts['floating_unwalkable']}), no duty {counts['closed_off']} (S or D in a "
        f"floating section, the other not or in its own: {counts['floating_no_duty']}; else "
        f"closed off), stations oriented by the duty's flow (swapped) {counts['swapped']}"
    )
    for r, g in groups:
        for note in g.get("notes", []):
            lines.append(f"  {r['name']} {g['members']}: {note}")
    ratios: dict[str, float] = {}
    for _, g in groups:
        for k, v in g.get("ratios", {}).items():
            ratios[k] = max(ratios.get(k, 0.0), v)
    lines.append(
        "largest |difference| / allowance: "
        + (", ".join(f"{k} {v:.3g}" for k, v in sorted(ratios.items())) or "none")
    )
    for label, key in (("find_station", "t_find"), ("second finder", "t_second")):
        lines.append(f"time per group, {label}: " + _times([g[key] for _, g in groups if key in g]))
    lines.append(
        "time per group curve: " + _times([g["t_curve"] for _, g in groups if "t_curve" in g])
    )
    lines.append(
        "time per project: " + _times([r["seconds"] for r in records if r["outcome"] == "checked"])
    )
    lines += system_lines(records)
    violations = violations_of(records)
    lines += violations[:200]
    lines.append(f"violations: {len(violations)}")
    return lines


def _prefixed(counts: Counter[str], prefix: str) -> Counter[str]:
    return Counter({k[len(prefix) :]: v for k, v in counts.items() if k.startswith(prefix)})


def system_lines(records: list[dict[str, Any]]) -> list[str]:
    """The report's lines on the group system curve (t1-t4)."""
    groups = [(r, g) for r in records for g in r.get("groups", [])]
    pumps = [(r, p) for r in records for p in r.get("pumps", [])]
    counts: Counter[str] = Counter()
    for _, g in groups:
        counts.update(g.get("counts", {}))
    one: Counter[str] = Counter()
    for _, p in pumps:
        one.update(p.get("counts", {}))
    maxima: dict[str, float] = {}
    for _, item in [*groups, *pumps]:
        for k, v in item.get("maxima", {}).items():
            maxima[k] = max(maxima.get(k, 0.0), v)
    stations = Counter(g["system_arrangement"] for _, g in groups if "system_arrangement" in g)
    lines = [
        f"group system curves (t1): stations without the PRV/PSV rule {sum(stations.values())} "
        f"({_tally(stations)}), of which refused with it for PRESSURE_CONTROL_INSIDE alone "
        f"{counts['system_pressure_control_inside']}; curves with a duty "
        f"{counts['system_curves']}, without {counts['system_no_duty']}; default flowMax by "
        f"{_tally(_prefixed(counts, 'default_range: '))}; the duty's flow outside the range "
        f"{counts['duty_outside_range']} ({_tally(_prefixed(counts, 'duty_outside_range: '))})",
        "stations whose S's part is D's (a bypass inside; without the PRV/PSV rule), read along "
        "the bypass by this module's oracle: "
        + _tally(Counter(g["bypass"] for _, g in groups if "bypass" in g))
        + f"; ways the oracle enumerated per station: largest "
        f"{max((g['bypass_ways'] for _, g in groups if 'bypass' in g), default=0)} (cap "
        f"{BYPASS_WAY_CAP})",
        "group system curve points by reason: " + _tally(_prefixed(counts, "point:")),
        f"system duty checks: agree {counts['system_agrees']}, on the vertical part (C2) "
        f"{counts['system_agrees_vertical']}; disagree, explained (listed with the notes): "
        + _tally(_prefixed(counts, "system_disagrees: ")),
        f"invariance (t2): curves compared {counts['invariance_curves']}, grid points "
        f"{counts['invariance_points']}; skipped: grid flows a duty stands for "
        f"{counts['invariance_duty_flow']}, edits refused "
        f"{_tally(_prefixed(counts, 'invariance_invalid: '))}, edited cases without a duty "
        f"{counts['invariance_no_duty']}, oriented the other way {counts['invariance_swapped']}",
        f"one-member stations (t3): pumps {len(pumps)}: "
        + _tally(Counter(p["outcome"] for _, p in pumps))
        + "; refused by reason "
        + _tally(Counter(c for _, p in pumps for c in p.get("reasons", [])))
        + f"; no duty {_tally(_prefixed(one, 'one_no_duty: '))}; compared with /system-curve "
        f"{one['one_compared']} pumps, {one['one_points']} points "
        f"({_tally(_prefixed(one, 'one_point:'))}), messages without a rise compared "
        f"{one['one_messages']}; the grid flow the duty stands for: "
        + _tally(_prefixed(one, "one_duty_flow: "))
        + f"; their system curves' points by reason {_tally(_prefixed(one, 'point:'))}; the "
        f"duty's flow outside the range {one['duty_outside_range']} "
        f"({_tally(_prefixed(one, 'duty_outside_range: '))}); system "
        f"duty checks agree {one['system_agrees']}, on the vertical part "
        f"{one['system_agrees_vertical']}, disagree explained "
        + _tally(_prefixed(one, "system_disagrees: ")),
    ]
    notes = [f"  {r['name']} [{p['pump']!r}]: {n}" for r, p in pumps for n in p.get("notes", [])]
    lines += notes[:NOTES_SHOWN]
    if len(notes) > NOTES_SHOWN:
        lines.append(f"  ... and {len(notes) - NOTES_SHOWN} more notes on pumps alone (--out)")
    lines.append(
        "largest values: "
        + (", ".join(f"{k} {v:.3g}" for k, v in sorted(maxima.items())) or "none")
    )
    invariance = [t for _, g in groups for t in g.get("t_invariance", [])]
    lines += [
        "time per group system curve (t4, "
        f"{SYSTEM_POINTS} flows and the duty's): "
        + _times([g["t_system"] for _, g in groups if "t_system" in g]),
        "time per invariance curve: " + _times(invariance),
        f"time per one-member system curve ({ONE_POINTS} flows and the duty's): "
        + _times([p["t_one"] for _, p in pumps if "t_one" in p]),
        "time per /system-curve of the same pump: "
        + _times([p["t_own"] for _, p in pumps if "t_own" in p]),
    ]
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m tests.differential.pump_group_check",
        description="Check the pump group curves over the corpus (pump-groups.md §9.1, §9.2).",
    )
    parser.add_argument("--workers", type=int, default=2, help="worker processes (default 2)")
    parser.add_argument("--only", default="", help="only projects whose name starts with this")
    parser.add_argument(
        "--every", type=int, default=1, help="check every K-th project of the selection"
    )
    parser.add_argument("--out", default="", help="write every project's record to this file")
    args = parser.parse_args(argv)
    every = max(1, args.every)
    selection = [t for t in items() if t[0].startswith(args.only)][::every]
    print(
        f"projects: {len(selection)}" + (f" (every {every}th: a sample)" if every > 1 else ""),
        flush=True,
    )
    start = time.perf_counter()
    records = check_all(selection, args.workers)
    if args.out:
        with open(args.out, "w") as f:
            json.dump(records, f, indent=1, sort_keys=True)
    print("\n".join(summarize(records)))
    print(f"wall time: {time.perf_counter() - start:.1f} s with {args.workers} workers")
    sys.exit(1 if violations_of(records) else 0)


if __name__ == "__main__":
    main()
