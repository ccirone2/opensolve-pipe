"""System curve seen by one pump (design §13, SDD §5.1).

At each flow Q the pump is replaced by a fixed-flow link that carries Q from its suction port to
its discharge port, whatever its own control (a speed-controlled pump's control is replaced
too, CLAUDE.md D11); every other element keeps its own law and status rules (other pumps keep
running, other speed-controlled pumps keep regulating, check and control valves open, close or
throttle as the network drives them), and the network is solved with the usual outer loop.
The system head at Q is the head the pump would have to add there:

    H_sys(Q) = EGL(discharge) − EGL(suction)

which is the pump's operating head where the system curve meets the pump curve. At zero flow
with both sides of the pump in one closed-off section (a pump in a loop behind a closed valve),
the head is the difference of that section's zero-flow heads (``status.closed_off_sections``).

Every point whose forced flow passes with a determined head reports that head (owner's decision
of 2026-10-23, TSD §12). Each point starts from the previous converged one (continuation); one
that ends without a head, while the flow has a way through, is solved again from the network's
initial state and then from it with the control valves open (EPANET 2.2's badvalve state), and
the first of these solves that gives a head, or finds a valve in series at its switch, is used.
The rules admit more than one state there: a series FCV, PRV or PSV that starts active (as in
the initial state, or after a point where it held its setpoint) sees no fixed head between it
and the forced flow, which is a cut link, and is closed as starved (``gga``), leaving a
closed-off section between them that every later point inherited before; open, the valve passes
the flow. From the initial state the rules open it again at a flowing point below its switch,
but at zero flow nothing drives it open, so that point needs the open start. No other start is
tried for a flowing point beyond what every way from the pump's discharge back to its suction
can pass that way (``flow_limit``: a cut of FCVs at their setpoints and one-way elements against
the flow), which no steady state carries, nor for a point below the least flow that assigned
flows need through the pump (the limit's floor: a demand on its discharge side that a one-way
element keeps every fixed head from feeding, or a supply on its suction side that one keeps from
draining); both are the least cuts, the true maximum flow (``_least_cuts``,
docs/proposals/solver-limits.md §6.2 B1-1). A point at the limit is also solved with each FCV of
the cut held open, to find whether it sits at its switch (``_held_open_switch``), and one at the
limit (or its floor) with a head, where every element across the cut passes nothing that way, is
tested for those elements closed (``_closed_at_limit``, docs/proposals/loose-ends.md §2 SC-3;
``_close_cut``, ``_moves_freely``); one at a floor equal to the limit, first for a ray each way
(``_both_ways``). A point with no head says which case it is and why
(``SystemCurvePointResult.message``), and the same as data (``.reason``: the
case's code with the ids and numbers the message quotes, built with it, ``PointReason``):

- no way through: a side of the pump reaches no reservoir or reference node, nor the pump's other
  side, through elements that statuses set by the user leave open (and check valves whose cracking
  head is a finite number, ``never_opening``), so no steady state carries a forced flow (at zero
  flow the head is undetermined); no other start is tried;
- no steady state carries it: its flow is beyond the cut's limit, or below the floor that
  assigned flows set, and the elements across the cut are named with their rules (a series FCV
  above its setpoint, a check valve against the flow), with the assigned-flow nodes counted;
- no steady state found: from every start the status rules close elements that cut a side of
  the pump off (a PRV whose outlet side needs more than its setting, a PSV whose inlet would
  fall below it), named with their rules;
- an undetermined head: a side of the pump has no fixed pressure (closed off at zero flow, or
  carrying flow on a free level), or a control valve in series sits at its switch (an FCV
  passing exactly its setpoint, a PRV with its outlet or a PSV with its inlet at its setting,
  within the status rules' tolerances), where it could also hold the flow throttled with any
  higher head, so nothing fixes the pressure between it and the pump and nothing that pressure
  moves changes its status; or, at the flow limit, every element across the cut passes no flow
  (a check valve, an FCV with nothing to pass, open at zero flow; a PRV or PSV at its setting),
  where closed it could also hold any higher head, nothing else fixes that pressure and nothing
  it moves changes its status. Whether that pressure moves freely is shown by the move engine
  (``_moves_freely``, docs/proposals/solver-limits.md §6.1): a one-way element passing no flow
  bounds the move only as its own rule says, a pocket beyond one is dragged along where it
  must follow, and an open PRV or PSV passing flow inside the moving part holds its far side at
  its setting where it is a bridge. Where something bounds the move, only a segment of heads
  holds, and where heads below the one solved may hold too (a part of the pump's side bounded
  only by elements passing nothing, ``_lower_may_hold``), heads on both sides do: no one-sided
  bound says either, and the point keeps the head as solved. At the floor the same holds
  mirrored, for any lower head (``_closed_at_limit`` with direction −1); and at a floor equal to
  the limit, where from one state the limit's cut shows every higher head holding and the
  floor's every lower one, any head holds (``_both_ways``; docs/proposals/solver-limits.md
  §6.2). Where such a point converges from no start, the cut passing nothing (the status rules
  close it, and nothing fixes the pressure on one side of the pump, where the forced and
  assigned flows meet), that side's port is held at fixed levels as a reservoir would hold it,
  after every other point of the request, and the same is read from a level where it passes no
  flow (``_anchored_closed_cut``, ``AnchorProbes``; docs/proposals/solver-limits.md §6.3);
- not converged, with the outer loop's message.

Points not reached before a request's time budget runs out (``budget.py``) have no head
either, and say so.

Default flow range: 0 to 1.2 × the largest flow of the pump curve's points × the speed ratio s
(the curve's flow range at the operating speed, by the affinity laws, plus 20 %); for a
speed-controlled pump, s is its ``speed`` field, its maximum speed.
"""

import dataclasses
import heapq
import math
import weakref
from collections import deque
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal, NamedTuple

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ...models.api import SystemCurveReason, SystemCurveStart
from ...models.components import ControlValve, Pump
from ...models.project import Project
from ..fluids import fluid_properties
from .budget import SolveDeadlineError, check_budget
from .builder import BuiltNetwork, build_network
from .gga import CONTINUITY_ATOL, CONTINUITY_RTOL, BridgeSteps, solve_gga
from .network import CLOSED, NORMAL, LinkMode, LinkState, SolverLink, SolverNetwork
from .npsh import atmospheric_pressure, npsh_available
from .status import (
    HTOL,
    KIND_NAMES,
    QTOL,
    RULES,
    Control,
    ControlKind,
    OuterLoopResult,
    RerunRole,
    Status,
    _closed_bound,
    _dead_band,
    active_state,
    closed_off_sections,
    cracking_head_overflows,
    initial_controls,
    rerun_bound,
    run_outer_loop,
    search_allowance,
    setpoint_head,
)

D6_RTOL = 0.005
"""D6's relative allowance on a head (0.5 %, CLAUDE.md D6): a vertical's foot within it of the
lowest head that holds is the same answer (D13; ``_lower_may_hold``)."""
D6_HEAD_FLOOR = 0.01
"""m: D6's absolute floor on a head's allowance (CLAUDE.md D6; ``_lower_may_hold``)."""

DEFAULT_RANGE_FACTOR = 1.2
"""The default system curve spans 0 to this × the pump curve's largest flow × s (design §13)."""


class PumpNotFoundError(LookupError):
    """The requested pump id is not a pump of the project (HTTP 404, NOT_FOUND)."""


class FlowRangeError(ValueError):
    """The requested flow range is empty (HTTP 400, VALIDATION_ERROR)."""


_STARTS: dict[SystemCurveStart, str] = {
    "solve": "the network's own solve",
    "previous_point": "the last converged point's solution",
    "initial": "the network's initial state",
    "initial_open": "that state with its control valves open",
}
"""How a message names each start a point was solved from (``_message``)."""


@dataclass(frozen=True)
class PointReason:
    """Why a point has no head, as data (``models.api.SystemCurvePoint.reason`` and the fields
    after it): the code of the case its message describes and the ids and numbers that message
    quotes, built where the message is, from the same values."""

    code: SystemCurveReason
    component_ids: tuple[str, ...] = ()
    """The pumps and valves the message names, in its order; 'not_converged': the outer loop's
    ``oscillating_components`` (the controls and branches its message names as the cause, maybe
    none: ``models.results.ConvergenceReport.oscillating_components``), and the message may name
    other elements and nodes in words only (those closed around a part no fixed head reaches and
    its assigned-flow nodes, an unsupported wye)."""
    assigned_flow_node_ids: tuple[str, ...] = ()
    """'beyond_limit', 'below_floor': the assigned-flow nodes the bound counts
    (``FlowLimit.assigned``), in id order."""
    limit_flow: float | None = None
    """m³/s. 'beyond_limit': the limit's flow (negative: the reverse flow the pump would have to
    pass is its opposite); 'below_floor': the floor's flow."""
    passed_flow: float | None = None
    """m³/s. 'beyond_limit', 'below_floor': what the elements across the cut pass that way
    together (``_passed``)."""
    open_head: float | None = None
    """m. 'valve_at_switch': the head across the pump with the valve fully open; at the flow
    limit or its floor with every element across the cut passing no flow, the solve's, with them
    open at zero flow or at their settings (``_closed_at_limit``); with 'both', no bound: the head
    of the state that shows any head holding (``_both_ways``)."""
    open_head_bound: Literal["lower", "upper", "both"] | None = None
    """'valve_at_switch': 'lower' where the message says 'at or above' the open head, 'upper'
    where it says 'at or below' (``_head_side``; ``_closed_at_limit``: 'lower' at the flow limit,
    'upper' at its floor), 'both' where it says any head holds, at a floor equal to the limit
    (``_both_ways``; docs/proposals/solver-limits.md §6.2)."""
    starts_tried: tuple[SystemCurveStart, ...] = ()
    """'no_steady_state_found': the starts the message lists, in its order (``_STARTS``)."""


@dataclass(frozen=True)
class KeptSwitch:
    """A control valve in series at its switch at a point that keeps its head
    (docs/proposals/solver-limits.md §6.1 B2-5): throttled, the valve could also hold the flow
    with heads across the pump on ``side`` of the point's, but the move engine did not show that
    every one of them holds (``_moves_freely``: something may bound the pressure the valve frees,
    so that only a segment of them may hold, which no one-sided bound says; or an element is
    taken as one that may change, or the move takes more than ``MOVE_CHECKS``, where a true
    vertical is lost), and the point keeps the head as solved, with the valve open
    (``_switch_message``)."""

    component_id: str
    kind: ControlKind
    side: Literal["above", "below"]
    """'above': the heads the valve throttled could hold lie above the point's (as at a
    'lower' bound); 'below': below it (``_head_side``)."""


@dataclass(frozen=True)
class SystemCurvePointResult:
    flow: float
    """m³/s through the pump, suction -> discharge."""
    head: float | None
    """EGL(discharge) − EGL(suction), m; None when the point has no head (module docstring)."""
    converged: bool
    """True when the point has a head."""
    message: str
    """Why the point has no head ('' when it has one)."""
    reason: PointReason | None = None
    """Why the point has no head, as data (None when it has one)."""
    npsh_available: float | None = None
    """NPSHa at the pump's suction at this flow, m (``npsh.npsh_available`` of the point's
    suction EGL, as the solve's own NPSHa); None without a head, a vapor pressure or the
    atmospheric pressure, or where the suction's pressure level is undetermined."""
    kept_switch: KeptSwitch | None = None
    """Where the point has a head with a control valve in series at its switch whose claim the
    move engine refused, that valve (``KeptSwitch``); None otherwise. Not in the API, where a
    point with a head has no message: a pump group's system duty check reads it, where a duty
    that holds above the kept head is another steady state, not a disagreement
    (``pump_groups._system_duty_check``)."""


def find_pump(project: Project, pump_id: str) -> Pump:
    for comp in project.components:
        if comp.id == pump_id and isinstance(comp, Pump):
            return comp
    raise PumpNotFoundError(f"no pump with id '{pump_id}' in the project")


@dataclass(frozen=True)
class Words:
    """How a system curve's messages name what its flow is forced through (``Forced``)."""

    noun: str
    inlet: str
    """The side the forced flow is drawn from."""
    outlet: str
    """The side it is delivered to."""
    head: str
    """What the curve's value is called: EGL(outlet) − EGL(inlet)."""


PUMP_WORDS = Words("pump", "suction", "discharge", "head")
STATION_WORDS = Words("station", "inlet", "outlet", "rise")


@dataclass(frozen=True)
class Forced:
    """What a system curve forces its flow through: a pump's own link, replaced by the fixed
    flow (design §13), or a pump station's virtual link from its inlet S to its outlet D in a
    copy of the network that holds every link inside the station closed
    (``BuiltNetwork.held_closed``; ``services.pump_groups.system_network``, CLAUDE.md D21). The
    status rules never govern it: a forced pump is fixed (``status.initial_controls``), and the
    virtual link is no element's."""

    link_index: int
    suction: str
    """The node key the forced flow is drawn from: the pump's suction, the station's inlet."""
    discharge: str
    """The node key it is delivered to: the pump's discharge, the station's outlet."""
    pump_id: str | None = None
    """The pump replaced; None for a station's virtual link."""
    words: Words = PUMP_WORDS
    ids: tuple[str, ...] = ()
    """The components a station's virtual link stands for, its pumps: where the outer loop names
    the forced link among the controls it cannot settle (``oscillating_components``, by link
    key), a point names these instead (``_read``), as a pump's point names the pump."""

    def pumps(self, q: float) -> dict[str, float]:
        """``run_outer_loop``'s ``forced_flows`` for a forced flow q: the pump's, or for a
        station's virtual link an empty map, never None, so that every solve of the curve is a
        system-curve solve as a pump's is (``initial_controls`` starts an active relief valve
        open there, CLAUDE.md D23)."""
        return {self.pump_id: q} if self.pump_id is not None else {}

    def links(self, q: float) -> dict[int, float] | None:
        """``run_outer_loop``'s ``forced_links`` for a forced flow q."""
        return None if self.pump_id is not None else {self.link_index: q}


def pump_forced(built: BuiltNetwork, pump_id: str) -> Forced:
    """A pump's own link as the forced element (D10)."""
    data = built.pumps[pump_id]
    return Forced(data.link_index, data.suction, data.discharge, pump_id)


def _forced(built: BuiltNetwork, element: "str | Forced") -> Forced:
    return pump_forced(built, element) if isinstance(element, str) else element


def default_flow_max(built: BuiltNetwork, pump_id: str) -> float:
    """1.2 × the curve's largest flow × the speed ratio (a speed-controlled pump's maximum
    speed), m³/s (module docstring)."""
    data = built.pumps[pump_id]
    return DEFAULT_RANGE_FACTOR * data.curve.flow_range[1] * data.component.speed


def curve_flows(flow_min: float, flow_max: float, count: int) -> list[float]:
    """``count`` evenly spaced flows from flow_min to flow_max inclusive, m³/s."""
    return [float(q) for q in np.linspace(flow_min, flow_max, count)]


def never_opening(built: BuiltNetwork) -> list[str]:
    """The check valves no head opens, in id order: active, but with a cracking head that is not
    a finite number, so they start closed and their rule never opens them
    (``status.cracking_head_overflows``). A system curve takes them as it takes a valve the user
    locks closed: they pass no flow either way."""
    return sorted(cid for cid, data in built.valves.items() if cracking_head_overflows(data))


def has_way_through(built: BuiltNetwork, element: "str | Forced") -> bool:
    """Whether a forced flow through the pump can pass for some statuses: both of its sides reach a
    reservoir or reference node, or each other, through the network's links other than the pump's
    own, leaving out those that a status set by the user closes (a pump 'off', a valve 'isolated',
    'locked_closed' or 'failed_closed') and the check valves no head opens (``never_opening``).
    Every other element can open. An assigned-flow node is no way through: it fixes a flow, not a
    pressure (TSD §4.8), so a side that reaches only such nodes has no head at the one flow they
    could take, and no steady state at any other. For a pump station (``Forced``), the links inside
    it are held closed (``BuiltNetwork.held_closed``) and never open, and its sides are its inlet's
    and outlet's."""
    return _passes(built, _forced(built, element), never_opening(built))


def never_in_the_way(built: BuiltNetwork, element: "str | Forced") -> list[str]:
    """Of the check valves no head opens (``never_opening``), those that leave a forced flow
    without a way through (``has_way_through``), in id order: each that alone, able to open, would
    give one; where none alone would, a least set that together would, the others left out in id
    order, last first. Empty where there is a way, and where there would be none with all of them
    able to open: what closes it is then a status the user set."""
    forced, never = _forced(built, element), never_opening(built)
    if not never or _passes(built, forced, never) or not _passes(built, forced, ()):
        return []
    alone = [cid for cid in never if _passes(built, forced, [n for n in never if n != cid])]
    if alone:
        return alone
    needed = list(never)
    for cid in reversed(never):
        rest = [n for n in needed if n != cid]
        if _passes(built, forced, [n for n in never if n not in rest]):
            needed = rest
    return needed


def _passes(built: BuiltNetwork, forced: Forced, never: Collection[str]) -> bool:
    """``has_way_through``, with the valves of ``never`` alone taken as ones no head opens."""
    net = built.network
    blocked = (
        {
            control.link
            for control in initial_controls(built, forced.pumps(0.0)).values()
            if (control.fixed and control.status is Status.CLOSED) or control.component_id in never
        }
        | {forced.link_index}
        | built.held_closed
    )
    links = [link for link in net.links if link.index not in blocked]
    n = len(net.nodes)
    start = np.array([link.start for link in links], dtype=np.int64)
    end = np.array([link.end for link in links], dtype=np.int64)
    graph = coo_matrix((np.ones(len(links)), (start, end)), shape=(n, n))
    labels = connected_components(graph, directed=False)[1]
    suction = int(labels[net.node_index[forced.suction]])
    discharge = int(labels[net.node_index[forced.discharge]])
    fixed = {int(labels[node.index]) for node in net.nodes if node.fixed_head is not None}
    return suction == discharge or (suction in fixed and discharge in fixed)


@dataclass(frozen=True)
class FlowLimit:
    """The most forced flow that any steady state carries (``flow_limit``), with the least, where
    assigned flows set one (``floor``, the same fields)."""

    flow: float
    """m³/s: the capacity of the least cut, with the assigned flows it counts; inf when every
    way is unlimited. For a floor: the least forced flow, m³/s."""
    elements: tuple[tuple[Control, float], ...]
    """The elements across the cut with what each passes that way, m³/s, in id order: an FCV
    passed forwards its setpoint, a one-way element passed backwards 0 (for a floor, that way
    is from the pump's suction to its discharge)."""
    margin_nodes: int
    """The nodes on the pump's side of the cut, whose continuity residuals the margin allows."""
    assigned: tuple[str, ...] = ()
    """The assigned-flow nodes (nonzero flow) whose flows the bound counts, in id order."""
    floor: "FlowLimit | None" = None
    """The least forced flow any steady state carries, when assigned flows set one above zero
    (``flow_limit``); None otherwise."""


_Known = dict[int, tuple["weakref.ref[BuiltNetwork]", dict[Forced, FlowLimit]]]
"""The bounds a request has computed: by a network's identity, the network (held weakly, so an
identity a later network reuses is not mistaken for it) and each forced element's bounds."""
_limits: ContextVar[_Known | None] = ContextVar("flow_limits", default=None)


@contextmanager
def flow_limits() -> Iterator[None]:
    """Inside, a pump's (or a station's) bounds are computed once per built network and shared
    (``flow_limit``): one API request's (``workers.run_solve`` enters it with the request's time
    budget) or one curve's (``system_curve``, ``pump_groups.group_system_curve``), whose grid,
    limit flows and limit points each ask for them, 2 + k times on the same network
    (docs/proposals/solver-limits.md §6.2 B1-1: the review's cost of the true maximum flow). One
    entered inside another shares the outer one. Outside any (a bare ``system_curve_points``,
    scripts) each call computes them. A network is known by its identity, held weakly: nothing
    changes a built network's elements, statuses set by the user, setpoints, assigned flows or
    fixed heads between the calls of a request (a pump station's network, whose fixed heads the
    group curve sets per rise, is never asked)."""
    if _limits.get() is not None:
        yield
        return
    token = _limits.set({})
    try:
        yield
    finally:
        _limits.reset(token)


def flow_limit(built: BuiltNetwork, element: "str | Forced") -> FlowLimit:
    """The most forced flow through the pump in any steady state the status rules allow, and the
    least where assigned flows set one (``FlowLimit.floor``): ``_bounds``, computed once per
    network and pump inside ``flow_limits``."""
    forced = _forced(built, element)
    cache = _limits.get()
    if cache is None:
        return _bounds(built, forced)
    known = cache.get(id(built))
    if known is None or known[0]() is not built:
        known = cache[id(built)] = (weakref.ref(built), {})
    limit = known[1].get(forced)
    if limit is None:
        limit = known[1][forced] = _bounds(built, forced)
    return limit


def _bounds(built: BuiltNetwork, forced: Forced) -> FlowLimit:
    """The most forced flow through the pump in any steady state the status rules allow, by the
    max-flow min-cut theorem (Ford, L. R., and D. R. Fulkerson, "Maximal flow through a network",
    Canadian Journal of Mathematics 8, 1956, 399-404): the flow from the pump's discharge back to
    its suction, through the network and the fixed-head nodes (joined in one node: reservoirs and
    reference nodes supply or take any flow), is at most the capacity of any cut between them,
    and the most it can be is the least cut's. Capacities, from the status rules (``status``): an
    FCV the rules govern passes at most its setpoint forward and no reverse flow (``fcv_status``:
    open below it, active at it, closed on reverse flow); a check valve, PRV, PSV or pump they
    govern passes no reverse flow; a pipe, branch leg, open isolation valve or element a status
    set by the user holds open passes any flow either way; one it holds closed passes none,
    nor does a check valve no head opens (``never_opening``).

    Assigned flows (TSD §4.8) are fixed supplies and demands: a flow with them exists only if
    the net supply inside every node set S is at most the capacity leaving S (Gale, D., "A
    theorem on flows in networks", Pacific Journal of Mathematics 7(2), 1957, 1073-1082). The
    forced flow Q is a supply at the discharge and a demand at the suction, an assigned flow d
    a demand at its node, and the joined fixed-head node supplies the net of all of them, Σd.
    For S, the discharge's side (the suction outside it): Q − Σ_{d in S} d + [fixed heads in S]
    Σd ≤ capacity out of S. For the suction's side T, with S its complement: Q ≤ capacity into
    T − Σ_{d in T} d + [fixed heads in T] Σd. So a demand on the pump's side of a cut that no
    fixed head reaches takes part of the forced flow, and one beyond it adds to what the cut must
    pass. The same condition read the other way bounds Q from below (``FlowLimit.floor``): the net
    supply inside S is also at least minus the capacity entering it. A demand on the discharge's
    side that a one-way element keeps every fixed head from feeding, or a supply on the suction's
    side that one keeps from draining, passes only through the pump. Without assigned flows no
    floor is above zero, and none is computed. Whether there is one is decided exactly
    (``_least_cuts``): where the exact least is zero or less there is none, though the two cuts'
    sums below, in doubles, can leave some 1e-18 m³/s above zero (to 1.6.7 that was kept).

    1.6.2 to 1.6.6 tried two cuts only: the nodes the discharge reaches through unlimited ways
    and the nodes that reach the suction so (the smaller the limit), and for the floor the nodes
    that reach the discharge so and those the suction reaches (the larger). Those are tried first
    and kept, object for object, where one of them is the least (``_least_cuts``, exactly); where
    the least cut lies inside the network (FCVs crossing on parallel paths, a demand behind a PRV
    whose outlet the discharge does not reach: docs/proposals/solver-limits.md §6.2 B1-1), it is
    the cut the maximum flow leaves (the nodes its residual network reaches from the source, the
    least cut nearest it, whatever paths the flow took), with its elements, its nodes and the
    assigned flows it counts taken as for those two. A least cut with no element across it (set
    by the assigned flows alone) is not quoted, and the two cuts' bound stands.

    For a pump station (``Forced``, CLAUDE.md D21) the station's outlet D and inlet S take the
    discharge's and suction's places, and the links inside it, held closed
    (``BuiltNetwork.held_closed``), pass nothing."""
    net = built.network
    controls = {c.link: c for c in initial_controls(built, forced.pumps(0.0)).values()}
    hub = len(net.nodes)  # every reservoir and reference node
    ahead: list[list[int]] = [[] for _ in range(hub + 1)]
    behind: list[list[int]] = [[] for _ in range(hub + 1)]
    limited: list[tuple[int, int, float, Control]] = []  # (from, to, capacity, element)
    never = never_opening(built)

    def unlimited(a: int, b: int) -> None:
        ahead[a].append(b)
        behind[b].append(a)

    for node in net.nodes:
        if node.fixed_head is not None:
            unlimited(node.index, hub)
            unlimited(hub, node.index)
    for link in net.links:
        if link.index in built.held_closed:
            continue  # inside a pump station: held closed, passes nothing
        control = controls.get(link.index)
        a, b = link.start, link.end  # inlet -> outlet, suction -> discharge
        if link.index == forced.link_index or (control is not None and control.fixed):
            if control is not None and control.status is Status.OPEN and control.kind != "pump":
                unlimited(a, b)
                unlimited(b, a)
            continue  # the forced pump, or closed by a status the user set
        if control is not None and control.component_id in never:
            continue
        if control is None:
            unlimited(a, b)
            unlimited(b, a)
            continue
        limited.append((b, a, 0.0, control))  # no reverse flow
        if control.kind == "fcv":
            component = built.valves[control.component_id].component
            assert isinstance(component, ControlValve)
            limited.append((a, b, component.setpoint, control))
        else:
            unlimited(a, b)

    def reach(start: int, adjacency: list[list[int]]) -> set[int]:
        seen, queue = {start}, deque([start])
        while queue:
            for v in adjacency[queue.popleft()]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        return seen

    def counted(side: set[int]) -> tuple[str, ...]:
        """The assigned-flow nodes a cut with ``side`` counts, in id order."""
        return tuple(
            sorted({net.nodes[v].component_id for v in demands if hub in side or v in side})
        )

    suction, discharge = net.node_index[forced.suction], net.node_index[forced.discharge]
    demands = {node.index: node.demand for node in net.nodes if node.demand != 0.0}
    total = math.fsum(demands.values())
    everything = set(range(hub + 1))
    most, least = _least_cuts(hub, ahead, limited, demands, discharge, suction)
    floor: FlowLimit | None = None
    floor_side: set[int] = set()  # the suction's side of the floor's cut
    if demands:  # the floor (docstring): without assigned flows none is above zero
        feeding = reach(discharge, behind)  # the discharge's side: limited arcs enter it
        fed = reach(suction, ahead)  # the suction's side: limited arcs leave it
        for side, across, sign, other in (
            (
                feeding,
                [(cap, c) for a, b, cap, c in limited if a not in feeding and b in feeding],
                1,
                suction,
            ),
            (
                fed,
                [(cap, c) for a, b, cap, c in limited if a in fed and b not in fed],
                -1,
                discharge,
            ),
        ):
            if other in side or not across or not counted(side):
                continue
            inside = math.fsum(d for v, d in demands.items() if v in side)
            lowest = sign * (inside - (total if hub in side else 0.0)) - math.fsum(
                cap for cap, _ in across
            )
            if lowest > 0.0 and (floor is None or lowest > floor.flow):
                elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
                floor = FlowLimit(lowest, elements, len(side), counted(side))
                floor_side = everything - side if sign == 1 else side
        if (
            least is not None
            and least[0] > 0
            and (floor is None or least[0] > -_cut_value(floor_side, limited, demands, hub))
        ):  # the least cut lies inside the network (docstring)
            side = least[1]
            across = [(cap, c) for a, b, cap, c in limited if a in side and b not in side]
            inside = math.fsum(d for v, d in demands.items() if v in side)
            lowest = -(inside - (total if hub in side else 0.0)) - math.fsum(
                cap for cap, _ in across
            )
            if across and lowest > 0.0:
                elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
                floor = FlowLimit(lowest, elements, len(side), counted(side))
        elif least is None or least[0] <= 0:
            floor = None  # exactly none: what the sums above left is their round-off
    best = FlowLimit(math.inf, (), 0, floor=floor)
    reached = reach(discharge, ahead)  # the discharge's side: limited arcs leave it
    reaching = reach(suction, behind)  # the suction's side: limited arcs enter it
    if suction in reached:
        return best
    best_side: set[int] = set()  # the discharge's side of the limit's cut
    for side, across, sign in (
        (reached, [(cap, c) for a, b, cap, c in limited if a in reached and b not in reached], 1),
        (
            reaching,
            [(cap, c) for a, b, cap, c in limited if a not in reaching and b in reaching],
            -1,
        ),
    ):
        capacity = math.fsum(cap for cap, _ in across)
        if counted(side):  # Gale's condition (docstring)
            inside = math.fsum(d for v, d in demands.items() if v in side)
            capacity += sign * (inside - (total if hub in side else 0.0))
        if across and capacity < best.flow:
            elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
            best = FlowLimit(capacity, elements, len(side), counted(side), floor)
            best_side = side if sign == 1 else everything - side
    if most is not None and (
        best.flow == math.inf or most[0] < _cut_value(best_side, limited, demands, hub)
    ):  # the least cut lies inside the network (docstring)
        side = most[1]
        across = [(cap, c) for a, b, cap, c in limited if a in side and b not in side]
        if across:
            capacity = math.fsum(cap for cap, _ in across)
            if counted(side):
                inside = math.fsum(d for v, d in demands.items() if v in side)
                capacity += inside - (total if hub in side else 0.0)
            elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
            best = FlowLimit(capacity, elements, len(side), counted(side), floor)
    return best


def _supplies(demands: Mapping[int, float], hub: int) -> dict[int, Fraction]:
    """Each node's fixed supply, exactly: an assigned flow d supplies −d at its node, and the
    joined fixed-head node (``hub``) the net of them all, Σd (``_bounds``)."""
    supply = {v: -Fraction(d) for v, d in demands.items()}
    if demands:
        supply[hub] = sum((Fraction(d) for d in demands.values()), Fraction(0))
    return supply


def _cut_value(
    side: set[int],
    limited: Sequence[tuple[int, int, float, Control]],
    demands: Mapping[int, float],
    hub: int,
) -> Fraction:
    """Exactly, what the cut whose source side is ``side`` bounds the flow through it by: the
    capacity leaving ``side`` less the supply inside it (Gale's condition, ``_bounds``): the
    limit, for the discharge's side of a cut, and minus the floor for the suction's."""
    supply = _supplies(demands, hub)
    capacity = sum(
        (Fraction(cap) for a, b, cap, _ in limited if a in side and b not in side), Fraction(0)
    )
    return capacity - sum((supply.get(v, Fraction(0)) for v in side), Fraction(0))


def _least_cuts(
    hub: int,
    ahead: Sequence[Sequence[int]],
    limited: Sequence[tuple[int, int, float, Control]],
    demands: Mapping[int, float],
    discharge: int,
    suction: int,
) -> tuple[tuple[Fraction, set[int]] | None, tuple[Fraction, set[int]] | None]:
    """The most and the least forced flow exactly, each with the source side of its least cut
    (the nodes, ``hub`` among them, on the discharge's side for the most, on the suction's for the
    least), or None where unlimited (``_bounds``; docs/proposals/solver-limits.md §6.2 B1-1).

    The fixed supplies go through a super-source and a super-sink (Gale 1957: the source feeds
    each supply, each demand drains to the sink), the forced flow through an unlimited arc from
    the source to the discharge and one from the suction to the sink (for the least, the other
    way round). Every finite cut S between them holds the discharge (the suction) and has
    capacity P − b(S) + cap_out(S), P the supplies' sum and b(S) the supply inside S; Gale's
    condition for the forced flow Q, Q + b(S) ≤ cap_out(S) (−Q + b(S) ≤ cap_out(S)), so gives
    the most Q as the maximum flow less P and the least as P less it. Before it, the arcs
    unlimited both ways (a pipe, a branch leg, a valve open by a status the user set, a
    fixed-head node's join), and any cycle of unlimited arcs (the strongly connected parts of the
    unlimited arcs), are contracted, the supplies netted within each part: a finite cut never
    crosses an unlimited arc out of its side, so each such part lies on one side of every finite
    cut (a pump feeding a chain of 497 demands through pipes and tees is then one node with one
    net demand, where Edmonds–Karp's shortest augmenting paths took one search per demand,
    1.5 s; the review of B1). The maximum flow on what is left is Dinic's blocking flows
    (``_max_flow``), in exact arithmetic: every capacity and assigned flow is a binary float, a
    fraction whose denominator is a power of two, so each is counted in integers of the least
    common denominator's unit (Python's integers have no bound, so no tolerance decides which cut
    is least; the review of B-bounds, BB-API-1, measured ``fractions.Fraction`` at about half of
    the time)."""
    n = hub + 1
    rows = np.array([a for a in range(n) for _ in ahead[a]], dtype=np.int64)
    cols = np.array([b for a in range(n) for b in ahead[a]], dtype=np.int64)
    graph = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
    count, labels = connected_components(graph, directed=True, connection="strong")
    part: list[int] = labels.tolist()
    arcs: dict[tuple[int, int], Fraction | None] = {}
    for a in range(n):
        for b in ahead[a]:
            if part[a] != part[b]:
                arcs[(part[a], part[b])] = None
    for a, b, cap, _ in limited:
        key = (part[a], part[b])
        if key[0] == key[1] or cap <= 0.0:
            continue  # inside a part, or passing nothing that way
        if key not in arcs:
            arcs[key] = Fraction(cap)
        elif (known := arcs[key]) is not None:  # parallel limited arcs add; an unlimited one stays
            arcs[key] = known + Fraction(cap)
    net_supply = [Fraction(0)] * count
    for v, x in _supplies(demands, hub).items():
        net_supply[part[v]] += x
    unit = math.lcm(
        *(c.denominator for c in arcs.values() if c is not None),
        *(x.denominator for x in net_supply),
    )  # every value below is a whole number of 1/unit

    def whole(x: Fraction) -> int:
        return x.numerator * (unit // x.denominator)

    source, sink = count, count + 1
    base = [(u, v, None if c is None else whole(c)) for (u, v), c in arcs.items()]
    base += [(source, u, whole(x)) for u, x in enumerate(net_supply) if x > 0]
    base += [(u, sink, whole(-x)) for u, x in enumerate(net_supply) if x < 0]
    supplied = sum(whole(x) for x in net_supply if x > 0)

    def nodes(parts: set[int]) -> set[int]:
        return {v for v in range(n) if part[v] in parts}

    to_suction = [(source, part[discharge], None), (part[suction], sink, None)]
    most = _max_flow(count + 2, [*base, *to_suction], source, sink)
    least = None
    if demands:
        to_discharge = [(source, part[suction], None), (part[discharge], sink, None)]
        least = _max_flow(count + 2, [*base, *to_discharge], source, sink)
    return (
        None if most is None else (Fraction(most.total - supplied, unit), nodes(most.side)),
        None if least is None else (Fraction(supplied - least.total, unit), nodes(least.side)),
    )


class _MaxFlow(NamedTuple):
    """``_max_flow``'s answer."""

    total: int
    """The maximum flow, in whole units."""
    side: set[int]
    """The nodes the final residual network reaches from the source: the source side of the
    least cut nearest it, the same for every maximum flow."""
    phases: int
    """The blocking flows it took, each along one levelling of the residual network: what its
    cost grows with, counted where a clock would measure the host (the records review of the
    solver limits, R-1)."""


def _max_flow(
    size: int, arcs: Sequence[tuple[int, int, int | None]], source: int, sink: int
) -> _MaxFlow | None:
    """The maximum flow from ``source`` to ``sink`` over ``arcs`` (from, to, capacity in whole
    units, ``_least_cuts``; None: unlimited), exactly, with the nodes the final residual network
    reaches from the source (the source side of the least cut nearest it, the same for every
    maximum flow) and the phases it took (``_MaxFlow``); None where a way of unlimited arcs joins
    them.

    Dinic's blocking flows (Dinic, E. A., "Algorithm for solution of a problem of maximum flow in
    a network with power estimation", Soviet Math. Doklady 11, 1970, 1277-1280): each phase
    levels the residual network from the source and pushes flow along every shortest augmenting
    path, each node keeping its place in its arcs between them, and after each path the search
    goes back only to the first arc it emptied. A path's length counts its limited residual arcs
    only: an unlimited arc stays unlimited, adds nothing and is never emptied (the levels by a
    breadth-first search that takes unlimited arcs first, a 0-1 BFS). The unlimited arcs join
    different strongly connected parts (``_least_cuts``), so those of one level form no cycle and
    each phase's search ends; a limited arc's reverse is limited too, so no arc a phase adds to
    the residual network lies on a path as short as its, and each phase lengthens the shortest
    path, as in Dinic's proof. Counted so, the demands along a chain of one-way elements, each one
    stage further from the source, lie at one length and cost one phase, where a length in arcs
    took a phase each (one per stage of a chain of 330 running pumps, about 0.2 s a pump: the
    review of B-bounds, BB-API-1). The request's budget is checked at every phase and path
    (``check_budget``: SolveDeadlineError, SolveCancelledError)."""
    head: list[int] = []
    room: list[int | None] = []  # residual capacity; None: unlimited
    out: list[list[int]] = [[] for _ in range(size)]
    for u, v, capacity in arcs:
        out[u].append(len(head))
        head.append(v)
        room.append(capacity)
        out[v].append(len(head))  # its reverse, arc ^ 1
        head.append(u)
        room.append(0)

    def unlimited_way() -> bool:
        seen, queue = {source}, deque([source])
        while queue:
            for e in out[queue.popleft()]:
                if room[e] is None and head[e] not in seen:
                    seen.add(head[e])
                    queue.append(head[e])
        return sink in seen

    def levels() -> list[int]:
        level = [-1] * size
        level[source] = 0
        queue = deque([source])
        while queue:
            u = queue.popleft()
            for e in out[u]:
                r = room[e]
                if r == 0:
                    continue
                v, d = head[e], level[u] + (r is not None)
                if level[v] < 0 or d < level[v]:
                    level[v] = d
                    if r is None:
                        queue.appendleft(v)
                    else:
                        queue.append(v)
        return level

    if unlimited_way():
        return None
    total = phases = 0
    while True:
        check_budget()
        level = levels()
        if level[sink] < 0:
            return _MaxFlow(total, {v for v in range(size) if level[v] >= 0}, phases)
        phases += 1
        place = [0] * size
        path: list[int] = []
        u = source
        while True:  # a blocking flow along the levels
            if u == sink:
                push = min(r for e in path if (r := room[e]) is not None)
                for e in path:
                    r = room[e]
                    if r is not None:
                        room[e] = r - push
                    back = room[e ^ 1]
                    if back is not None:
                        room[e ^ 1] = back + push
                total += push
                emptied = next(i for i, e in enumerate(path) if room[e] == 0)
                u = head[path[emptied] ^ 1]  # back to the first arc it emptied
                del path[emptied:]
                check_budget()
                continue
            while place[u] < len(out[u]):
                e = out[u][place[u]]
                r = room[e]
                if r != 0 and level[head[e]] == level[u] + (r is not None):
                    break
                place[u] += 1
            else:  # a dead end: back up, and never come here again this phase
                if not path:
                    break  # no augmenting path left along the levels
                level[u] = -1
                u = head[path.pop() ^ 1]
                place[u] += 1
                continue
            path.append(e)
            u = head[e]


def _by_id(element: tuple[Control, float]) -> str:
    return element[0].component_id


def _margin(q: float, limit: FlowLimit) -> float:
    """What the rules and the solver tolerate around the limit, m³/s: Qtol of reverse flow
    through each element across the cut (``status``), and the GGA's continuity tolerance at
    each node on the pump's side, with the forced flow as its flow scale (``gga``)."""
    return len(limit.elements) * QTOL + limit.margin_nodes * (CONTINUITY_RTOL * q + CONTINUITY_ATOL)


def _beyond_limit(q: float, limit: FlowLimit) -> bool:
    """Whether q exceeds the limit by more than the margin (``_margin``). Within it the point
    is solved again as any other."""
    return q > limit.flow + _margin(q, limit)


def _below_floor(q: float, limit: FlowLimit) -> bool:
    """Whether q is below the limit's floor by more than the floor's margin (``_margin``)."""
    floor = limit.floor
    return floor is not None and q < floor.flow - _margin(q, floor)


def _at_limit(q: float, limit: FlowLimit) -> bool:
    """Whether a positive, finite limit (or floor) is q to within the margin (``_margin``):
    every steady state then passes each FCV across the cut at its setpoint
    (``_held_open_switch``)."""
    return 0.0 < limit.flow < math.inf and abs(q - limit.flow) <= _margin(q, limit)


def _beyond_message(limit: FlowLimit, w: Words = PUMP_WORDS) -> tuple[str, PointReason]:
    """Why no steady state carries a flow beyond the limit (``flow_limit``), in words and as
    data."""
    controls = [c for c, _ in limit.elements]
    kinds = [kind for kind in RULES if any(c.kind == kind for c in controls)]
    rules = "; ".join(RULES[kind] for kind in kinds)
    which = "which passes" if len(controls) == 1 else "which together pass"
    amount = f"at most {limit.flow:.6g} m³/s" if limit.flow > 0.0 else "no flow"
    passed, passed_flow = _passed(limit)
    reason = PointReason(
        "beyond_limit",
        tuple(c.component_id for c in controls),
        limit.assigned,
        limit_flow=limit.flow,
        passed_flow=passed_flow,  # limit.flow itself when no assigned flow is counted
    )
    if limit.assigned:
        if limit.flow < 0.0:  # the assigned flows need more than the cut passes
            ending = (
                f"the {w.noun} would have to pass {-limit.flow:.6g} m³/s in reverse: no forced "
                f"flow from its {w.inlet} to its {w.outlet}, zero included, has a steady state"
            )
        else:
            ending = f"the {w.noun} can pass {amount}"
        return (
            f"no steady state carries this flow: every way from the {w.noun}'s {w.outlet} back "
            f"to its {w.inlet}, through the network or a reservoir or reference node, passes "
            f"{_names(controls)}, {which} {passed} that way ({rules}), and with the "
            f"flows of assigned-flow node(s) {_quoted(limit.assigned)}, which take or supply "
            f"their flows whatever the pressure, {ending}"
        ), reason
    return (
        f"no steady state carries this flow: every way from the {w.noun}'s {w.outlet} back to "
        f"its {w.inlet}, through the network or a reservoir or reference node, passes "
        f"{_names(controls)}, {which} {amount} that way ({rules})"
    ), reason


def _below_message(floor: FlowLimit, w: Words = PUMP_WORDS) -> tuple[str, PointReason]:
    """Why no steady state carries a flow below the floor (``flow_limit``), in words and as
    data."""
    controls = [c for c, _ in floor.elements]
    kinds = [kind for kind in RULES if any(c.kind == kind for c in controls)]
    rules = "; ".join(RULES[kind] for kind in kinds)
    which = "which passes" if len(controls) == 1 else "which together pass"
    passed, passed_flow = _passed(floor)
    reason = PointReason(
        "below_floor",
        tuple(c.component_id for c in controls),
        floor.assigned,
        limit_flow=floor.flow,
        passed_flow=passed_flow,
    )
    return (
        f"no steady state carries this flow: every way from the {w.noun}'s {w.inlet} to its "
        f"{w.outlet}, through the network or a reservoir or reference node, passes "
        f"{_names(controls)}, {which} {passed} that way ({rules}), and with the flows "
        f"of assigned-flow node(s) {_quoted(floor.assigned)}, which take or supply their flows "
        f"whatever the pressure, the {w.noun} must pass at least {floor.flow:.6g} m³/s"
    ), reason


def _passed(limit: FlowLimit) -> tuple[str, float]:
    """What the elements across a cut pass that way together, in words and in m³/s."""
    passed = math.fsum(cap for _, cap in limit.elements)
    return (f"at most {passed:.6g} m³/s" if passed > 0.0 else "no flow"), passed


def _quoted(ids: Sequence[str]) -> str:
    return ", ".join(f"'{cid}'" for cid in ids)


def _names(controls: list[Control]) -> str:
    named = [f"{KIND_NAMES[c.kind]} '{c.component_id}'" for c in controls]
    return ", ".join(named[:-1]) + (" and " if len(named) > 1 else "") + named[-1]


def _closing(built: BuiltNetwork, outer: OuterLoopResult, forced: Forced) -> list[Control]:
    """The elements the status rules closed (not a status set by the user, nor a check valve no
    head opens, ``never_opening``) with a port in the closed-off or floating section of either
    side of the pump, in id order."""
    net = built.network
    never = never_opening(built)
    section, _ = closed_off_sections(built, outer.gga, outer.states)
    sides = {
        section[v]
        for v in (net.node_index[forced.suction], net.node_index[forced.discharge])
        if v in section
    }
    return [
        control
        for _, control in sorted(outer.controls.items())
        if not control.fixed
        and control.component_id not in never
        and control.status is Status.CLOSED
        and control.link != forced.link_index
        and (
            section.get(net.links[control.link].start) in sides
            or section.get(net.links[control.link].end) in sides
        )
    ]


def _flow_tolerance(outer: OuterLoopResult) -> float:
    """Qtol, or the inner solve's flow resolution where that is coarser, m³/s."""
    q_scale = float(np.max(np.abs(outer.gga.flows), initial=0.0))
    return max(QTOL, CONTINUITY_RTOL * q_scale + CONTINUITY_ATOL)


def _fcv_at_setpoint(built: BuiltNetwork, outer: OuterLoopResult, control: Control) -> bool:
    """Whether an FCV's solved flow is its setpoint (``_flow_tolerance``)."""
    component = built.valves[control.component_id].component
    assert isinstance(component, ControlValve)
    flow = float(outer.gga.flows[control.link])
    return abs(flow - component.setpoint) <= _flow_tolerance(outer)


def _switch_message(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    control: Control,
    what: str,
    head: float,
    checks: "_Checks",
) -> tuple[str, PointReason] | KeptSwitch | None:
    """Why the head is undetermined, in words and as data, if nothing fixes the pressure
    between this open valve at its switch and the pump: the inner solve's test with the valve
    active (``GgaResult.undetermined_links``, as ``status._over_controlled`` makes it).
    Throttled, the valve loses more head than fully open: across the pump that is a higher head
    when the valve draws from the part of the network the discharge is in or delivers into the
    suction's (as a valve in series does), a lower one when it delivers into the discharge's
    part or draws from the suction's (a valve beside the pump feeding an assigned flow there,
    ``_head_side``).

    A claim must be shown (docs/proposals/solver-limits.md §6.1 B2-5; CLAUDE.md D10): every head
    on that side holds only where the pressure the valve frees can move any distance with no
    element changing its status, the parts of the pump's ports that the valve held active leaves
    with no fixed level moving that way (``_moves_freely``; +1 for heads above, −1 below). Where
    the engine cannot show that (something may bound that move, as a PRV passing an assigned
    supply into the part that rises, which turns active at its setting and holds it, so that
    only a segment of heads holds; or the move takes more than the point's ``checks``), the
    valve is returned as kept (``KeptSwitch``), and the point keeps the head as solved, where
    1.1.0 to 1.6.6 claimed the vertical; None where the inner solve's test fixes the pressure."""
    trial = list(outer.states)
    trial[control.link] = active_state(built, built.valves[control.component_id])
    check = solve_gga(built.network, trial, tolerance=1.0, max_iterations=0)
    if not {control.link, forced.link_index} <= set(check.undetermined_links):
        return None
    net = built.network
    labels = _parts(built, trial)
    side = _head_side(built, labels, forced, control)
    pump_side = {int(labels[net.node_index[k]]) for k in (forced.suction, forced.discharge)}
    cut_off = frozenset(pump_side - _anchored(built, trial, labels))
    statuses = {control.link: Status.ACTIVE}
    direction: Literal[1, -1] = 1 if side == "above" else -1
    if not cut_off or not _moves_freely(
        built, outer, forced, trial, labels, cut_off, statuses, direction, checks
    ):
        return KeptSwitch(control.component_id, control.kind, side)
    reason = PointReason(
        "valve_at_switch",
        (control.component_id,),
        open_head=head,
        open_head_bound="lower" if side == "above" else "upper",
    )
    w = forced.words
    return (
        f"the {w.head} across the {w.noun} is undetermined: at this flow {what}, so the valve "
        f"could also hold it throttled, with any {w.head} across the {w.noun} at or "
        f"{side} {head:.6g} m (with the valve fully open), "
        f"and no reservoir or reference node fixes the pressure between the valve and the {w.noun}"
    ), reason


def _parts(built: BuiltNetwork, trial: Sequence[LinkState]) -> NDArray[np.int32]:
    """The part of the network each node is in, the parts joined by NORMAL links in ``trial``."""
    net = built.network
    joined = [
        link for link, state in zip(net.links, trial, strict=True) if state.mode is LinkMode.NORMAL
    ]
    start = np.array([link.start for link in joined], dtype=np.int64)
    end = np.array([link.end for link in joined], dtype=np.int64)
    n = len(net.nodes)
    graph = coo_matrix((np.ones(len(joined)), (start, end)), shape=(n, n))
    labels: NDArray[np.int32] = connected_components(graph, directed=False)[1]
    return labels


def _head_side(
    built: BuiltNetwork, labels: NDArray[np.int32], forced: Forced, control: Control
) -> Literal["below", "above"]:
    """'below' when the valve delivers into the part of the network the pump's discharge is in,
    or draws from the suction's (``labels``: the parts joined by NORMAL links in the trial with
    the valve active, ``_parts``), else 'above' (``_switch_message``)."""
    net = built.network
    link = net.links[control.link]  # inlet -> outlet
    inlet, outlet = int(labels[link.start]), int(labels[link.end])
    discharge = int(labels[net.node_index[forced.discharge]])
    suction = int(labels[net.node_index[forced.suction]])
    return "below" if outlet == discharge or inlet == suction else "above"


def _at_switch(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    q: float,
    head: float,
    checks: "_Checks",
) -> tuple[str, PointReason] | KeptSwitch | None:
    """Why a converged point's head is undetermined, in words and as data, if a control valve in
    series sits at its switch (module docstring), else the first such valve whose claim the move
    engine refused (``KeptSwitch``), else None. An open FCV whose flow is its setpoint
    (``_fcv_at_setpoint``), an open PRV whose outlet EGL is its setpoint head, or an open PSV
    whose inlet EGL is (within Htol: the rules then hold for the active state too) passes the
    same flow when active, throttled, with any head across the pump at or above this one where
    nothing bounds the pressure it frees (``_switch_message``; the valves in id order, their
    tests sharing the point's ``checks``)."""
    if q == 0.0:  # a zero forced flow supplies nothing: no pressure between it and a valve
        return None
    flows, heads = outer.gga.flows, outer.gga.heads
    net = built.network
    kept: KeptSwitch | None = None
    for cid, control in sorted(outer.controls.items()):
        if control.fixed or control.status is not Status.OPEN:
            continue
        if control.kind not in ("fcv", "prv", "psv"):
            continue
        valve = built.valves[cid]
        if control.kind == "fcv":
            edge = _fcv_at_setpoint(built, outer, control)
            what = f"FCV '{cid}' passes exactly its setpoint flow"
        else:
            port = valve.outlet if control.kind == "prv" else valve.inlet
            hset = setpoint_head(built, valve, flows)
            edge = abs(float(heads[net.node_index[port]]) - hset) <= HTOL
            where = "outlet" if control.kind == "prv" else "inlet"
            what = f"{KIND_NAMES[control.kind]} '{cid}' has its {where} at its setting"
        if edge:
            switch = _switch_message(built, outer, forced, control, what, head, checks)
            if isinstance(switch, KeptSwitch):
                kept = kept or switch
            elif switch is not None:
                return switch
    return kept


def _passes_nothing(outer: OuterLoopResult, control: Control, tolerance: float) -> bool:
    """Whether an element across a cut that passes nothing that way passes no flow in a state its
    rule would keep if it were closed (``_closed_at_limit``): open or already closed at zero flow
    (to within ``tolerance``), or a PRV or PSV active at zero flow, at its setting."""
    if abs(float(outer.gga.flows[control.link])) > tolerance:
        return False
    return control.status in (Status.OPEN, Status.CLOSED) or (
        control.status is Status.ACTIVE and control.kind in ("prv", "psv")
    )


@dataclass(frozen=True)
class _ClosedCut:
    """A solve's state with the elements across a cut closed (``_close_cut``)."""

    trial: list[LinkState]
    labels: NDArray[np.int32]
    """The part each node is in, the parts joined by NORMAL links in ``trial`` (``_parts``)."""
    cut_off: frozenset[int]
    """The parts of the pump's suction and discharge whose level nothing fixes (``_anchored``)."""
    across: tuple[Control, ...]
    named: tuple[Control, ...]
    """Those of ``across`` passing no flow open or at their setting, with a port in ``cut_off``,
    in id order (one its rule already closed stays closed)."""


def _close_cut(
    built: BuiltNetwork, outer: OuterLoopResult, forced: Forced, cut: FlowLimit
) -> _ClosedCut | None:
    """The solve's state with every element across ``cut`` closed, where each of them passes
    nothing that way (``flow_limit``'s capacity 0) and no flow (``_passes_nothing``) and that
    leaves a port of the pump in a part of the network whose level nothing fixes (``_anchored``,
    decided from the trial's parts, as ``_lower_may_hold`` and the switch's guard decide:
    docs/proposals/solver-limits.md §6.1 B2-4), with an element to name; else None. The inner
    solve's topology check, which this read before, stops at the first problem in link order and
    can list another control: an active PRV in a part the cut also frees, listed before the
    pump, hid the forced link, so that the same network gave one head or a vertical by the order
    of its components (the review's network ORD2)."""
    if not cut.elements or any(capacity != 0.0 for _, capacity in cut.elements):
        return None
    tolerance = _flow_tolerance(outer)
    across = tuple(outer.controls[c.component_id] for c, _ in cut.elements)
    if not all(_passes_nothing(outer, c, tolerance) for c in across):
        return None
    trial = list(outer.states)
    for c in across:
        trial[c.link] = CLOSED
    net = built.network
    labels = _parts(built, trial)
    pump_side = {int(labels[net.node_index[k]]) for k in (forced.suction, forced.discharge)}
    cut_off = frozenset(pump_side - _anchored(built, trial, labels))
    if not cut_off:
        return None
    named = tuple(
        c
        for c in across
        if c.status is not Status.CLOSED
        and {int(labels[net.links[c.link].start]), int(labels[net.links[c.link].end])} & cut_off
    )
    if not named:
        return None
    return _ClosedCut(trial, labels, cut_off, across, named)


def _moves_freely(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    trial: Sequence[LinkState],
    labels: NDArray[np.int32],
    cut_off: frozenset[int],
    statuses: Mapping[int, Status],
    direction: Literal[1, -1],
    checks: "_Checks",
) -> bool:
    """Whether every head across the pump from the solve's on, the way ``direction`` takes it
    (+1: each higher, the discharge's side rising or the suction's falling; −1: each lower),
    holds at this flow with every element's status rule (``status``, EPANET 2.2's on EGL,
    CLAUDE.md D9) keeping its status, once ``trial`` frees the parts ``cut_off`` of the pump's
    ports (``labels``, ``_parts``): the solve's state with the elements across a cut closed
    (``_close_cut``) or a valve at its switch held active (``_switch_message``), ``statuses``
    holding their statuses in it (docs/proposals/solver-limits.md §6.1 B2-2, the move engine;
    loose-ends.md §2 SC-3: a claim must be shown).

    Flows stay as solved (each part's are set by the forced and assigned flows), and a link with
    both ports in one part keeps the head across it. Every one-way element passing no flow
    (``_REOPENING``: a check or relief valve, an FCV, a PRV, a PSV or a pump, to within
    ``_flow_tolerance``) is a constraint between the parts on its two sides, not a join: open at
    zero flow it sits at its switch, closed with no margin, so the part on one side may be left
    behind (``_link_change``). Only a part of a pump port that the trial frees moves, one at a
    time, the other port's part staying put: the discharge's the way of ``direction``, or the
    suction's the other way. A part with neither port nor a fixed level (a pocket) stays where
    it is unless an element between it and the moving part would change its status, and is then
    dragged along (``_drags_freely``, which takes the links nearest the moving port first,
    ``_order``). A move holds where no element changes its status but an open PRV (PSV) passing
    flow inside the rising (falling) part, which turns active at its setting where it is a
    bridge and its outlet's (inlet's) side stays there while the rest moves on, once everything
    has been shown to move together up to that setting. The move is refused where an anchored
    part (``_anchored``), the other port's part or the moving part itself bounds it, so that only
    some of those heads may hold (a segment, not a ray), which no one-sided bound says; where an
    element is taken as one that may change though it need not (a closed PRV or PSV with a
    forward head, or an open PRV or PSV that is no bridge, inside the moving part: a true
    vertical refused, docs/roadmap.md §2); and where showing the move takes more moves than the
    point's ``checks`` have left (``MOVE_CHECKS``). A status the user set never changes. The
    forced link and links held closed are no element's."""
    net = built.network
    discharge = int(labels[net.node_index[forced.discharge]])
    suction = int(labels[net.node_index[forced.suction]])
    if discharge == suction:
        return False
    tolerance = _flow_tolerance(outer)
    flows = outer.gga.flows
    split = list(trial)
    held = dict(statuses)
    for c in outer.controls.values():
        if c.fixed or c.link in built.held_closed or c.kind not in _REOPENING:
            continue
        if split[c.link].mode is LinkMode.NORMAL and abs(float(flows[c.link])) <= tolerance:
            split[c.link] = CLOSED  # at zero flow: a constraint, not a join
            held.setdefault(c.link, Status.CLOSED)
    parts = _parts(built, split)
    anchored = _anchored(built, split, parts)
    down = int(parts[net.node_index[forced.discharge]])
    up = int(parts[net.node_index[forced.suction]])
    if down == up:
        return False
    for part, other, move, port, freed in (
        (down, up, direction, forced.discharge, discharge),
        (up, down, -direction, forced.suction, suction),
    ):
        if part in anchored or freed not in cut_off:
            continue  # only a part the cut (or the valve held active) frees moves
        if not checks.take():
            return False
        at = net.node_index[port]
        if _drags_freely(
            built,
            outer,
            forced,
            _Move(split, parts, {part: move}, anchored | {other}),
            held,
            at,
            _order(built, at),
            checks,
        ):
            return True
    return False


MOVE_CHECKS = 256
"""The most moves the tests of one point check (each a call of ``_drags_freely``, a phase-1
check included, ``_Checks``), past which they refuse (docs/proposals/solver-limits.md §6.1
B2-2, as built; the review of B-engine). With n open PRVs or PSVs passing flow that may turn
active on the way, each set of them that may have reached its setting on the way is a move to
check (so every order in which they may reach their settings is checked): n PRV zones off one
header take 2^n moves (2^8 = 256), k zones of m in series (m + 1)^k, n PRVs in series n + 1,
the one nearest the pump first (``_order``), however the project lists them. The budget bounds
the moves; what bounds the time is that one move checks each link a bounded number of times
(``_drags_freely``) and that every move checks the request's time budget (``_Checks.take``):
at the schema's 1,000 components (8 zones and 965 pockets, 256 moves at a point) /solve took
3.8 s, where B-engine's rescan took 240.8 s (measured). The
design's 1,500 random networks need at most 3 moves and the corpus's system curves 2
(measured). A refusal keeps the head as solved: 1.6.6's answer at the flow limit, but at a
control valve's switch, which 1.1.0 to 1.6.6 claimed, a vertical withdrawn, true where nothing
else bounds the move (``test_a_switch_past_the_move_budget_keeps_its_head``)."""


@dataclass
class _Checks:
    """The moves one point's tests may still check (``MOVE_CHECKS``): ``_closed_at_limit``'s,
    each of ``_at_switch``'s valves' and each of ``_held_open_switch``'s FCVs' share them."""

    left: int = MOVE_CHECKS

    def take(self) -> bool:
        """Whether one more move may be checked, counting it. The engine runs between solves,
        so each move first checks the request's time budget (``budget.check_budget``): a
        deadline that passes raises ``SolveDeadlineError`` (the point is not computed) and a
        client that goes ``SolveCancelledError``, as in a solve (the review's BE-COST)."""
        check_budget()
        if self.left == 0:
            return False
        self.left -= 1
        return True


@dataclass(frozen=True)
class _Order:
    """The order ``_drags_freely`` takes links in for a move from one pump port (``_order``)."""

    links: tuple[int, ...]
    """The link indices, nearest the port first."""
    rank: tuple[int, ...]
    """Each link's place in ``links``, by link index."""
    incident: tuple[tuple[int, ...], ...]
    """The links each node is a port of, by node index."""


def _order(built: BuiltNetwork, port: int) -> _Order:
    """The links by their hop distance from the pump's ``port`` (the nearer of a link's ports;
    every link counts as a hop, the forced one too), their keys (component and connection ids,
    which a project's elements do not share) breaking ties: an order that does not depend on
    the order in which the project lists its components and connections, which the solver
    network's link indices follow (the review's BE-ORDER). Taken nearest first, n open PRVs in
    series take n + 1 moves listed either way, where in link order, listed from the far end,
    they took 2^n (``MOVE_CHECKS``)."""
    net = built.network
    incident: list[list[int]] = [[] for _ in net.nodes]
    for link in net.links:
        incident[link.start].append(link.index)
        incident[link.end].append(link.index)
    hops = {port: 0}
    queue = deque([port])
    while queue:
        v = queue.popleft()
        for k in incident[v]:
            for w in (net.links[k].start, net.links[k].end):
                if w not in hops:
                    hops[w] = hops[v] + 1
                    queue.append(w)
    far = len(net.nodes)  # past every reachable node
    links = sorted(
        net.links,
        key=lambda link: (
            min(hops.get(link.start, far), hops.get(link.end, far)),
            link.key,
            link.kind.value,
        ),
    )
    rank = [0] * len(net.links)
    for place, link in enumerate(links):
        rank[link.index] = place
    return _Order(
        tuple(link.index for link in links), tuple(rank), tuple(tuple(k) for k in incident)
    )


@dataclass(frozen=True)
class _Move:
    """A move of ``_drags_freely``: the trial's links (``trial``) and its parts (``labels``),
    how each part moves (``moves``: +1 up, −1 down; a part absent stays put) and the parts that
    may not follow (``fixed``: the anchored ones, the other pump port's and a held side)."""

    trial: Sequence[LinkState]
    labels: NDArray[np.int32]
    moves: dict[int, int]
    fixed: set[int]


def _members(labels: NDArray[np.int32]) -> dict[int, list[int]]:
    """The nodes of each part (``labels``, ``_parts``)."""
    members: dict[int, list[int]] = {}
    for v, part in enumerate(labels.tolist()):
        members.setdefault(part, []).append(v)
    return members


def _drags_freely(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    move: _Move,
    statuses: Mapping[int, Status],
    port: int,
    order: _Order,
    checks: _Checks,
    skip: frozenset[int] = frozenset(),
) -> bool:
    """Whether ``move`` holds with every status rule keeping its status, the parts it drags
    along included (``_moves_freely``): each link whose ports' parts move is tested
    (``_link_change``). A link that would change unless the part that stays put follows drags
    that part along, unless the part may not follow (``move.fixed``); one that would change
    whatever follows refuses the move, but for an open PRV (PSV) passing flow inside a rising
    (falling) part. That valve turns active at its setting and holds its outlet's (inlet's)
    side, which stays there while the rest moves on, where the valve is a bridge (closed, it
    splits its part) and that side holds no pump port moving (``port``): first everything
    moving, the held side with it, is shown to move up to that setting (``skip``: that valve's
    own rule left out, as for each valve so detached on the way), and then the held side stays
    put. Without that first step the design's prototype drew a vertical where only a segment
    holds, by the order of two open PRVs in series (the review of 2026-12-15, its network DET).
    After it the move starts again from its own parts, the held side fixed: a pocket dragged
    along only because the held side moved stays put with it (the review of B-engine, BE-ORDER:
    kept moving, it 'opened' a check valve into the held side, and a true vertical was refused
    or admitted by the order the project listed them in). ``statuses``: the trial's, where they
    differ from the solve's. Each phase-1 check is a move ``checks`` counts, and the move is
    refused once ``MOVE_CHECKS`` have been checked.

    The links are taken in ``order`` (``_order``), each time the first whose rule would change,
    from a queue: every link at the start and again after a detach, and after a drag only the
    links of the part that starts moving, since a link's rule depends only on how its ports'
    parts move and on what a detach changes. So one move checks each link at most about three
    times, plus three times per detach (itself a move), where B-engine scanned every link again
    after each drag (O(pockets × links) a move: the review's BE-COST)."""
    net = built.network
    controls = {c.link: c for c in outer.controls.values()}
    trial, labels, fixed = move.trial, move.labels, set(move.fixed)
    moves = dict(move.moves)
    held = dict(statuses)
    members = _members(labels)
    queue = list(range(len(order.links)))  # every link, by its place in ``order``: a heap
    while queue:
        link = net.links[order.links[heapq.heappop(queue)]]
        a = moves.get(int(labels[link.start]), 0)  # how the inlet's part moves
        b = moves.get(int(labels[link.end]), 0)  # how the outlet's part moves
        if (a, b) == (0, 0) or link.index == forced.link_index:
            continue
        control = controls.get(link.index)
        if link.index in built.held_closed or (control is not None and control.fixed):
            continue
        change = _link_change(built, outer, link, control, a, b, held)
        if change is None or (change == "self" and link.index in skip):
            continue
        if (
            change == "self"
            and control is not None
            and a == b
            and held.get(link.index, control.status) is Status.OPEN
            and ((control.kind == "prv" and a > 0) or (control.kind == "psv" and a < 0))
        ):
            # It turns active at its setting and holds its outlet's (inlet's) side there.
            split = list(trial)
            split[link.index] = CLOSED
            parts = _parts(built, split)
            kept, feed = (link.end, link.start) if control.kind == "prv" else (link.start, link.end)
            if int(parts[kept]) in (int(parts[feed]), int(parts[port])):
                return False  # no bridge, or the pump's own side would be held
            here = _Move(trial, labels, moves, fixed)
            if not checks.take():
                return False  # more moves to check than MOVE_CHECKS: refused
            if not _drags_freely(
                built, outer, forced, here, held, port, order, checks, skip | {link.index}
            ):
                return False  # up to the setting, something else changes first
            fixed = {int(parts[v]) for v in range(len(net.nodes)) if int(labels[v]) in fixed}
            fixed.add(int(parts[kept]))
            moves = {}  # the move's own parts move again; the drags are made afresh
            for v in range(len(net.nodes)):
                way = move.moves.get(int(move.labels[v]), 0)
                if way and int(parts[v]) not in fixed:
                    moves[int(parts[v])] = way
            trial, labels = split, parts
            held[link.index] = Status.ACTIVE
            members = _members(labels)
            queue = list(range(len(order.links)))
            continue
        if change == "self" or (a != 0 and b != 0):
            return False
        other = int(labels[link.end] if a != 0 else labels[link.start])
        if other in fixed:
            return False  # the part that would have to follow may not
        moves[other] = a if a != 0 else b
        for v in members[other]:  # only the links of the part that starts moving change
            for k in order.incident[v]:
                heapq.heappush(queue, order.rank[k])
    return True


def _link_change(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    link: SolverLink,
    control: Control | None,
    a: int,
    b: int,
    statuses: Mapping[int, Status],
) -> Literal["drag", "self"] | None:
    """How a link's status rule meets a move of its inlet's part by ``a`` and its outlet's by
    ``b`` (+1 up, −1 down, 0 staying put; not both 0): None where it keeps its status, 'drag'
    where it changes unless the part that stays put follows the moving one, 'self' where it
    changes whatever follows (``_drags_freely``). ``statuses``: the trial's, where they differ
    from the solve's. With the head across it, inlet to outlet, rising (``a`` above ``b``) or
    falling:

    - a pipe or branch leg: kept inside one part; between two (a dead leg), 'self';
    - closed (``_REOPENING``'s kinds but a PRV or PSV): one that opens once that head rises (a
      check or relief valve, an FCV, or a pump as its gain falls), 'drag' as it rises;
    - a closed PRV or PSV: kept as its inlet falls or its outlet rises; as the other side moves
      alone, 'drag' where ``_closed_bound`` bounds that side the way it moves; with both sides in
      one part, 'self' where the head across it is forward by more than Htol (it opens, or turns
      active, at some level), kept where it is not or is unknown (a closed-off pocket dragged
      along, placed with no forward head across it); both sides moving apart, 'self';
    - active: an FCV, 'drag' as that head falls (it opens); a PRV, 'self' where its outlet moves
      or its inlet falls (it holds its outlet, or opens); a PSV, 'self' where its inlet moves or
      its outlet rises; a speed-controlled pump holding its setpoint, 'self' between two parts;
    - open, or at its minimum speed (a NORMAL link): 'self' between two parts; inside one, an
      open PRV whose part rises reaches its setting and turns active, as an open PSV whose part
      falls does: 'self' (``_drags_freely`` lets such a valve passing flow hold its side);
    - an FCV whose setpoint is zero (``_shut_at_zero``), in any status and move: kept. Its flow
      never changes: closed against a reverse head it stays closed, and once a forward head
      would open it, its rule turns it active at once, holding 0 m³/s with any forward head
      across it (``fcv_status``), so it passes nothing whatever the heads at its ends do
      (docs/proposals/solver-limits.md §6.3 B-closed: as read before, a closed one reopened as
      its head rose, refusing the rays of the skeptics' J and J2)."""
    same = a == b
    rises = not same and (a > 0 or b < 0)  # H_inlet − H_outlet rises
    falls = not same and (a < 0 or b > 0)  # ... or falls
    if control is None:
        return None if same else "self"
    if control.kind == "fcv" and _shut_at_zero(built, control, _flow_tolerance(outer)):
        return None  # an FCV of setpoint 0 passes nothing whatever the heads (the tolerance, a
        # max over every flow, read for an FCV only: the second review's BC2-A2)
    status = statuses.get(link.index, control.status)
    kind = control.kind
    heads = outer.gga.heads
    if status is Status.CLOSED and kind in ("prv", "psv"):
        h1, h2 = float(heads[link.start]), float(heads[link.end])
        if same:
            if not (math.isfinite(h1) and math.isfinite(h2)):
                return None  # a dragged closed-off pocket: placed with no forward head across
            return None if h1 - h2 <= HTOL else "self"
        if a != 0 and b != 0:
            return "self"
        if falls:
            return None  # its inlet falls or its outlet rises: a closed PRV or PSV stays closed
        unknown: Literal["inlet", "outlet"] = "inlet" if a != 0 else "outlet"
        known = h2 if a != 0 else h1
        hset = setpoint_head(built, built.valves[control.component_id], outer.gga.flows)
        if not (math.isfinite(known) and math.isfinite(hset)):
            return "drag"
        bound = _closed_bound(kind, unknown, known, hset)
        if bound is not None and (bound[0] == "upper") == ((a if a != 0 else b) > 0):
            return "drag"
        return None
    if status is Status.CLOSED:
        return "drag" if rises else None
    if status is Status.ACTIVE:
        if kind == "fcv":
            return "drag" if falls else None
        if kind == "prv":
            return "self" if b != 0 or a < 0 else None
        if kind == "psv":
            return "self" if a != 0 or b > 0 else None
        return None if same else "self"  # a speed-controlled pump holding its setpoint
    if not same:
        return "self"
    if status is Status.OPEN and ((kind == "prv" and a > 0) or (kind == "psv" and a < 0)):
        return "self"
    return None


def _anchored(
    built: BuiltNetwork, trial: Sequence[LinkState], labels: NDArray[np.int32]
) -> set[int]:
    """The parts of ``trial`` (``labels``, ``_parts``) whose level is fixed: those holding a
    reservoir or reference node, and, grown from them, a part whose level an active PRV or PSV
    holds (the outlet's or the inlet's) once the valve's other port lies in an anchored part.
    A valve held against a part that is itself free fixes nothing (GgaResult's 'loose' check)."""
    net = built.network
    anchored = {int(labels[node.index]) for node in net.nodes if node.fixed_head is not None}
    held: list[tuple[int, int]] = []  # (the held part, the valve's other part)
    for link, state in zip(net.links, trial, strict=True):
        if state.mode is LinkMode.FIXED_DOWNSTREAM_HEAD:
            held.append((int(labels[link.end]), int(labels[link.start])))
        elif state.mode is LinkMode.FIXED_UPSTREAM_HEAD:
            held.append((int(labels[link.start]), int(labels[link.end])))
    grew = True
    while grew:
        grew = False
        for part, other in held:
            if part not in anchored and other in anchored:
                anchored.add(part)
                grew = True
    return anchored


_REOPENING = ("check", "relief", "fcv", "pump", "prv", "psv")
"""The one-way kinds, whose rules pass no reverse flow: at zero flow each sits where it would pass
flow once the head across it, inlet to outlet, rises (a check valve; a relief valve, whose rule
is the check valve's on the EGL difference with its set pressure's head h_set as the cracking
head, ``status``: relative, check-like with h_set, not an absolute pressure; an FCV; a pump, as
its gain falls below its shutoff; an open PRV or PSV), and it passes nothing while that head
falls. ``_lower_may_hold`` reopens one open at zero flow where a lower head across the pump
would raise the head across it, and ``_moves_freely`` takes each at zero flow as a constraint
between the parts it joins, not a join (docs/proposals/solver-limits.md §6.1 B2-2, B2-3). Of
these, only a PRV or PSV active at its setting holds an absolute pressure at zero flow."""


def _shut_at_zero(built: BuiltNetwork, control: Control, tolerance: float) -> bool:
    """Whether ``control`` is an FCV whose setpoint is zero (to within ``tolerance``): open at
    zero flow, it holds any forward head across it once active, passing nothing
    (``_lower_may_hold``)."""
    if control.kind != "fcv":
        return False
    component = built.valves[control.component_id].component
    assert isinstance(component, ControlValve)
    return abs(component.setpoint) <= tolerance


def _lower_may_hold(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    cut: FlowLimit,
    allowance: float,
    direction: Literal[1, -1] = 1,
) -> bool:
    """Whether a head across the pump below the solve's may hold at this flow too, every flow as
    solved (``_closed_at_limit``; docs/proposals/loose-ends.md §2 SC-3, the skeptics' second and
    third reviews of 2026-11-28 and 2026-11-29; solver-limits.md §6.1 B2-3). ``direction``: the
    claim's, +1 for 'lower' at the flow limit (heads below the solve's are tested, as below); −1
    for 'upper' at its floor, where every move is mirrored (heads above are tested: the
    discharge's part rising, the suction's falling; solver-limits.md §6.2 B1-3), the rest as
    written.

    The test starts from a trial of ``outer.states`` in which every element passing no flow
    (``_flow_tolerance``; one whose status the user set keeps it, and links held closed stay
    closed) is closed, the elements across ``cut`` among them (one its rule closed stays so: it
    may move away from its far side). If a port of the pump then lies in a part whose level
    nothing fixes (``_anchored``: decided from the trial's parts, not from the inner solve's
    topology check, which stops at the first problem in link order and can list another valve;
    the skeptics' fourth review, 2026-11-29), that part is bounded only by elements that pass
    nothing, or by control valves holding a flow.

    That part could move: the discharge's part down, the suction's part up, which lowers the
    head. An anchored part (a reservoir, a reference node, or a head an active PRV or PSV holds
    against an anchored part) stays where it is, and so does a pocket (a part with neither a
    fixed level nor a port of the pump) unless an element at its switch drags it. The trial
    gives back only what that move forces:
    - an element closed here that was open at zero flow, of a kind in ``_REOPENING`` (a relief
      valve too, whose rule is relative), is reopened (NORMAL) where the move would raise the
      head across it, inlet to outlet: it would pass flow, so it joins the moving part to the
      part on its far side, which then holds it where that part is anchored, or is dragged
      along where it is a pocket;
    - a PRV active at zero flow whose outlet's part falls against an anchored inlet's part, or
      a PSV whose inlet's part rises against an anchored outlet's, is restored to its held state:
      it would pass flow to hold its setting, and holds its side's level;
    - an FCV open and passing exactly its setpoint (``_fcv_at_setpoint``: at its switch) starts
      the trial active, holding its setpoint, so it joins nothing: as the head across it, inlet
      to outlet, rises, it throttles and holds its flow, leaving the part beyond it where it is
      (a pocket it feeds, an assigned flow equal to its setpoint). It is rejoined (NORMAL) where
      the move would lower that head: fully open, it could not pass its setpoint, so the part
      beyond follows (the mirror of a reopening; the review of B-bounds, BB-API-2:
      docs/proposals/solver-limits.md §10). Rejoined, it is the join the solve has, so it gives
      back nothing the solve did not have. An FCV the rules hold active is already held so;
      none is rejoined (inside its throttling margin heads either way hold);
    - a Crane branch leg passing no flow beside a flow through its branch, closed here too (the
      solver holds such a leg at zero flow anywhere in its zero-flow band, ``status._dead_band``,
      TSD §5.4, so the line beside it may move that far with the far side staying put: the
      adversarial review's BE-ADV-2), is reopened where the move takes its port past the band's
      end within ``allowance`` of where it lies: D6's allowance on the head
      (``_closed_at_limit``), spent leg by leg (the legs by branch id, an order the project's
      listing does not set), so that a foot claimed so lies within D6 of the lowest head that
      holds (the same answer, CLAUDE.md D13).
    The test repeats until both ports' parts are anchored (no lower head holds, as far as such
    moves go), or a reopening the move forced joins them into one part (the two moves
    contradict, so none holds), or nothing more is given back (a lower head may hold). Where the
    trial itself leaves both ports in one part that nothing fixes, before any move, the test
    refuses.

    Two conservative choices refuse some verticals that hold only upward (a refusal keeps the
    head as solved, 1.6.2's answer):
    - an element closed by its rule with some margin is left closed, so lower heads within the
      margin count as holding (a relief valve closed with a margin across a standby: heads within
      it hold);
    - an element of a kind outside ``_REOPENING`` is left closed.
    An FCV whose setpoint is zero (to within ``_flow_tolerance``) is left closed too: reopened, it
    turns active at zero flow and holds any forward head across it, passing nothing, so it joins
    nothing, and lower heads hold (the skeptics' network J2, its FCV of setpoint 0 across the
    cut open at zero flow, claimed 'lower' where heads 1 m below hold: the review of B-engine,
    BE-J2, older than 1.6.7).

    Examples it refuses: a second one-way element at zero flow that closes as the pump's other
    side moves, a pocket with nothing fixing it behind an element of the cut, and a floor equal
    to the limit (``_both_ways`` tries it first; to 1.6.6 ``flow_limit``'s two cuts did not see
    that floor). Examples it keeps vertical: a standby
    fed through a double or triple check valve, by a standby pump with its foot and discharge
    check valves, or through a PRV or a relief valve and a check valve, where an element
    reopens or the PRV is restored; and a duty and a standby pump between the same headers,
    where the standby, reopening, joins the two ports' parts."""
    tolerance = _flow_tolerance(outer)
    flows = outer.gga.flows
    net = built.network
    across = {c.component_id for c, _ in cut.elements}
    trial = list(outer.states)
    reopening: list[Control] = []
    holding: list[Control] = []  # PRVs and PSVs active at their settings, passing no flow
    for c in outer.controls.values():
        if c.fixed or c.link in built.held_closed or abs(float(flows[c.link])) > tolerance:
            continue
        if c.component_id in across and c.status is Status.CLOSED:
            continue  # one its rule closed may move away from its far side
        trial[c.link] = CLOSED
        if c.status is Status.OPEN and (c.component_id in across or c.kind in _REOPENING):
            if not _shut_at_zero(built, c, tolerance):
                reopening.append(c)
        elif c.status is Status.ACTIVE and c.kind in ("prv", "psv"):
            holding.append(c)
    throttling: list[Control] = []  # FCVs open at exactly their setpoints: they may throttle
    for c in outer.controls.values():
        if c.kind != "fcv" or c.fixed or c.link in built.held_closed:
            continue
        if (
            c.status is Status.OPEN
            and trial[c.link].mode is LinkMode.NORMAL
            and _fcv_at_setpoint(built, outer, c)
        ):
            trial[c.link] = active_state(built, built.valves[c.component_id])
            throttling.append(c)
    heads = outer.gga.heads
    banded: list[tuple[SolverLink, float, float]] = []  # legs, their ports' room down and up, m
    for _, tracker in sorted(outer.branches.items()):
        for port, k in tracker.geometry.legs.items():
            if trial[k].mode is not LinkMode.NORMAL or abs(float(flows[k])) > tolerance:
                continue
            band = _dead_band(built, dataclasses.replace(tracker, dead_leg=port), flows, heads)
            if band is None:
                continue  # no flow through the branch, or no cited correlation: no band
            low, high = band.limits
            at = float(heads[net.links[k].end])
            trial[k] = CLOSED
            banded.append((net.links[k], at - low, high - at))
    discharge, suction = net.node_index[forced.discharge], net.node_index[forced.suction]
    forced_back = False  # a reopening or a restoring the move forced
    while True:
        labels = _parts(built, trial)
        fixed = _anchored(built, trial, labels)
        down, up = int(labels[discharge]), int(labels[suction])
        if down in fixed and up in fixed:
            return False  # the head across the pump is fixed
        if down == up:
            return not forced_back  # one part: free, unless a reopening joined it
        move = dict.fromkeys(fixed, 0)
        if down not in fixed:
            move[down] = -direction
        if up not in fixed:
            move[up] = direction
        opened = []
        for c in reopening:
            link = net.links[c.link]  # inlet -> outlet
            a, b = move.get(int(labels[link.start])), move.get(int(labels[link.end]))
            if (a is None) != (b is None):  # a pocket on one side: it stays put
                a, b = a or 0, b or 0
            if a is not None and b is not None and a > b:  # the head across it would rise
                opened.append(c)
        joined = []
        for item in banded:
            leg = item[0]  # centre -> port
            a, b = move.get(int(labels[leg.start])), move.get(int(labels[leg.end]))
            if (a is None) != (b is None):  # a pocket on one side: it stays put
                a, b = a or 0, b or 0
            if a is None or b is None or a == b:
                continue
            room = item[1] if a > b else item[2]  # how far its port may go inside the band
            if room <= allowance:  # it leaves the band within D6: it would pass flow
                allowance -= room
                joined.append(item)
        restored = []
        for c in holding:
            link = net.links[c.link]
            a, b = move.get(int(labels[link.start])), move.get(int(labels[link.end]))
            if (c.kind == "prv" and (a, b) == (0, -1)) or (c.kind == "psv" and (a, b) == (1, 0)):
                restored.append(c)  # it would pass flow to hold its setting
        rejoined = []
        for c in throttling:
            link = net.links[c.link]  # inlet -> outlet
            a, b = move.get(int(labels[link.start])), move.get(int(labels[link.end]))
            if (a is None) != (b is None):  # a pocket on one side: it stays put
                a, b = a or 0, b or 0
            if a is not None and b is not None and a < b:  # the head across it would fall
                rejoined.append(c)  # fully open, it could not pass its setpoint: a join again
        if not opened and not restored and not joined and not rejoined:
            return True
        for c in rejoined:  # the solve's own join: nothing given back (``forced_back``)
            trial[c.link] = NORMAL
            throttling.remove(c)
        if not opened and not restored and not joined:
            continue
        for c in opened:
            trial[c.link] = NORMAL
            reopening.remove(c)
        for item in joined:
            trial[item[0].index] = NORMAL
            banded.remove(item)
        for c in restored:
            trial[c.link] = outer.states[c.link]
            holding.remove(c)
        forced_back = True


def _closed_at_limit(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    limit: FlowLimit,
    head: float,
    known: tuple[float, float] | None = None,
    checks: "_Checks | None" = None,
    direction: Literal[1, -1] = 1,
) -> tuple[str, PointReason] | None:
    """Why a converged point at the flow limit (``_at_limit``) has an undetermined head, in words
    and as data, where every element across the cut passes nothing that way, else None
    (docs/proposals/loose-ends.md §2 SC-3). Such a cut (check valves, FCVs, PRVs, PSVs, relief
    valves or pumps against the flow: ``flow_limit``'s capacity 0) bounds the forced flow by the
    assigned flows alone, and at the limit each of its elements passes exactly nothing (to within
    ``_flow_tolerance``): open at zero flow, losing nothing, or a PRV or PSV active at its setting
    (``_passes_nothing``), and the head is the solve's, ``head``. Closed, each holds a pressure on
    its outlet side above that on its inlet side (it passes no reverse flow), its outlet lying on
    the discharge's side of the cut and its inlet on the suction's (``flow_limit``'s arcs run
    outlet to inlet). Every link that can open between the two sides of the cut, the forced one
    aside, is one of its elements (a finite cut crosses no link that passes flow both ways), so
    closing those may leave the pump's side of it with no fixed pressure, where the forced
    flow and the assigned flows meet (``_close_cut``). Where it does, and that side can move any
    distance the way that raises the head with no element changing its status (the move engine,
    ``_moves_freely``, direction +1: docs/proposals/solver-limits.md §6.1 B2-2), every head
    across the pump at or above ``head`` holds too, so the bound is 'lower', as at a series
    FCV's switch. There is no finding where something else fixes that pressure, where some
    element bounds the move (a PRV passing an assigned supply into the discharge's side: only a
    segment of heads holds), or where heads below ``head`` may hold too
    (``_lower_may_hold``: a part of the pump's side bounded only by elements passing nothing, a
    floor equal to the limit among them; or ``known``, a head and D6's allowance that a steady
    state at this flow is known to have, below ``head`` by more than the allowance, the duty
    check's own test, ``pump_groups._on_vertical``: a pump group's duty, ``pump_groups``),
    which no one-sided bound says (the skeptics' reviews of 2026-11-28). The elements named are
    those passing no flow open or at their setting with a port on the pump's side so cut off, in
    id order (one its rule already closed stays closed at every higher head). A cut that holds an
    FCV passing its setpoint is ``_at_switch``'s and ``_held_open_switch``'s, not this.
    ``checks``: the moves the point's tests may still check (``MOVE_CHECKS``; a fresh budget
    where None).

    At the floor (``limit`` the floor, ``direction`` −1: docs/proposals/solver-limits.md §6.2
    B1-3), the mirror: the floor's cut runs from the suction's side to the discharge's, so closed
    it lets its side move the other way, the discharge's part falling or the suction's rising,
    and every head at or below ``head`` holds ('upper'), where nothing bounds that move and no
    higher head may hold (``_lower_may_hold`` mirrored; ``known`` above ``head`` by more than its
    allowance). The words say 'at this flow, the floor, ' and 'at or below'."""
    cut = _close_cut(built, outer, forced, limit)
    if cut is None:
        return None
    if known is not None and not (
        known[0] >= head - known[1] if direction == 1 else known[0] <= head + known[1]
    ):  # as the duty check's own test is written (``_on_vertical``), to the last bit
        return None  # a head on the other side holds there: the case's own solve has it
    allowance = max(D6_RTOL * abs(head), D6_HEAD_FLOOR)
    if _lower_may_hold(built, outer, forced, limit, allowance, direction):
        return None  # heads on the other side may hold too, which no one-sided bound says
    statuses = {c.link: Status.CLOSED for c in cut.across}
    checks = _Checks() if checks is None else checks
    if not _moves_freely(
        built, outer, forced, cut.trial, cut.labels, cut.cut_off, statuses, direction, checks
    ):
        return None  # the move is not shown free: a segment, a conservative refusal or the budget
    named = list(cut.named)
    kinds = [kind for kind in RULES if any(c.kind == kind for c in named)]
    rules = "; ".join(RULES[kind] for kind in kinds)
    verb, it, them = ("passes", "it", "it") if len(named) == 1 else ("pass", "they", "them")
    w = forced.words
    reason = PointReason(
        "valve_at_switch",
        tuple(c.component_id for c in named),
        open_head=head,
        open_head_bound="lower" if direction == 1 else "upper",
    )
    where, side = ("the flow limit", "above") if direction == 1 else ("the floor", "below")
    return (
        f"the {w.head} across the {w.noun} is undetermined: at this flow, {where}, "
        f"{_names(named)} {verb} no flow ({rules}), so {it} could also be closed, with any "
        f"{w.head} across the {w.noun} at or {side} {head:.6g} m ({_closed_state(named)}), "
        f"and no reservoir or reference node fixes the pressure between {them} and the {w.noun}"
    ), reason


def _closed_state(named: Sequence[Control]) -> str:
    """How the elements a closed cut names stand at the point: open at zero flow, or a PRV or PSV
    at its setting (``_closed_at_limit``, ``_both_ways``)."""
    them = "it" if len(named) == 1 else "them"
    opened = [c for c in named if c.status is Status.OPEN]
    held = [c for c in named if c.status is Status.ACTIVE]
    setting = "its setting" if len(held) == 1 else "their settings"
    if not held:
        return f"with {them} open at zero flow"
    if not opened:
        return f"with {them} at {setting}, passing no flow"
    return (
        f"with {_names(opened)} open at zero flow and {_names(held)} at {setting}, passing no flow"
    )


def _fcv_passes_at_most(built: BuiltNetwork, outer: OuterLoopResult, control: Control) -> bool:
    """Whether an FCV's solved flow is at most its setpoint (``_flow_tolerance``): a state its
    rule allows, open below its setpoint or at it (``fcv_status``; AC-1, ``_held_open_switch``)."""
    component = built.valves[control.component_id].component
    assert isinstance(component, ControlValve)
    flow = float(outer.gga.flows[control.link])
    return flow <= component.setpoint + _flow_tolerance(outer)


def _side_ray(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    cut: FlowLimit,
    head: float,
    direction: Literal[1, -1],
    checks: "_Checks",
) -> tuple[list[Control], str] | None:
    """The elements of ``cut`` that show every head across the pump on one side of ``head``
    holding at this flow in the state ``outer`` (``direction`` +1: at or above it, the limit's cut;
    −1: at or below it, the floor's), with the words for how (throttled or closed, and how they
    stand), else None (``_both_ways``; docs/
    proposals/solver-limits.md §6.2 B1-2, B1-4): an FCV of the cut passing exactly its setpoint,
    at its switch with its heads on that side (``_switch_message``, the move engine's guard
    included); or every element of a cut that passes nothing closed, its side free to move that
    way (``_close_cut``, ``_moves_freely``). Nothing is tested on the other side: the other cut's
    ray says it."""
    want = "lower" if direction == 1 else "upper"
    for c, capacity in cut.elements:
        if c.kind != "fcv" or capacity <= 0.0:
            continue
        control = outer.controls[c.component_id]
        if control.status is Status.CLOSED or not _fcv_at_setpoint(built, outer, control):
            continue
        what = f"FCV '{c.component_id}' passes exactly its setpoint flow"
        switch = _switch_message(built, outer, forced, control, what, head, checks)
        if isinstance(switch, tuple) and switch[1].open_head_bound == want:
            return [
                control
            ], f"throttled, FCV '{c.component_id}' (passing exactly its setpoint flow)"
    closed = _close_cut(built, outer, forced, cut)
    if closed is None:
        return None
    statuses = {c.link: Status.CLOSED for c in closed.across}
    if not _moves_freely(
        built,
        outer,
        forced,
        closed.trial,
        closed.labels,
        closed.cut_off,
        statuses,
        direction,
        checks,
    ):
        return None
    named = list(closed.named)
    return named, f"closed, {_names(named)} (passing no flow, {_closed_state(named)})"


HeldSolves = dict[tuple[str, ...], OuterLoopResult]
"""One point's solves with FCVs held open, by the ids held (``_held_solve``)."""


def _held_solve(
    built: BuiltNetwork,
    forced: Forced,
    q: float,
    held: tuple[str, ...],
    solves: HeldSolves,
    *,
    tolerance: float,
    max_iterations: int,
) -> OuterLoopResult:
    """The network with the forced element carrying q and the FCVs ``held`` held open
    (``status.initial_controls``), every other element following its rules from the initial
    state: solved once per point and held set (``solves``, the point's), so that where
    ``_both_ways`` and ``_held_open_switch`` hold the same FCV (at a floor equal to the limit
    where the limit's FCV is the only one of either cut that passes flow) the point runs one
    solve, which a curve's search allowance (``status.search_allowance``) counts once (the merge
    of B-bounds, docs/proposals/solver-limits.md §10: merged as built, the second copy counted
    again and read what the first had left). Read for a finding (a claim, words, or a kept
    switch's head), never as the next point's start, it runs again with bridge steps wherever it
    fails so, the bound on the run again ended or not, and counts for nothing there
    (``status.RerunRole`` 'finding'; F4-F1: through the app, 11 of the merge of B-bounds' plugged
    meeting networks read 'both' from such a state after the limit point's own run again and its
    open start's had failed); but once one of the point's held-open states has run again without
    a converged answer that stands, its later ones take no run again where the bound has ended
    ('aside'; the review of F4-F1, F-2: beside F4's failing comb, 20 FCVs across a cut, each held
    open in turn, ran again and failed until the request ran out of its 45 s budget with Haswell's
    OpenBLAS kernel, the limit point not computed)."""
    if held not in solves:
        failed = any(s.bridge_rerun not in (None, "converged", "left_out") for s in solves.values())
        solves[held] = run_outer_loop(
            built,
            tolerance=tolerance,
            max_iterations=max_iterations,
            forced_flows=forced.pumps(q),
            held_open=held,
            forced_links=forced.links(q),
            rerun="aside" if failed else "finding",
        )
    return solves[held]


def _both_ways(
    built: BuiltNetwork,
    forced: Forced,
    q: float,
    limit: FlowLimit,
    outer: OuterLoopResult,
    *,
    tolerance: float,
    max_iterations: int,
    checks: "_Checks",
    held_solves: HeldSolves | None = None,
) -> "_Solved | None":
    """Why a point at a floor equal to the flow limit has an undetermined head, any head holding,
    in words and as data, where that is shown, else None (docs/proposals/solver-limits.md §6.2
    B1-2, B1-4; CLAUDE.md D10: a claim must be shown). There the limit's cut and the floor's each
    bound the forced flow, and every steady state at that flow has both at their switches. In one
    steady state, the limit's cut showing every head at or above its head holding (an FCV of it at
    its switch, throttled, or its elements passing nothing, closed, ``_side_ray``, direction +1)
    and the floor's every head at or below it (−1), every head holds: openHeadBound 'both', its
    openHead that state's head. The states tried: the point's own solve (``outer``, where it
    converged), and then, only where that shows no ray each way, the network with every FCV of
    both cuts held open together (each FCV of a cut otherwise ends active where the other is, and
    the forced flow, the other's setpoint and the assigned flows then fix a balance with nothing
    fixing its pressure: the skeptic of 2026-11-26), every other element following its rules from
    the initial state (``_held_solve``, once per point and held set, ``held_solves`` the point's).
    As built, B-bounds solved that network before reading either state; merged with slice A's
    search allowance and F4's bound on the run again, that spent both on a solve the point does
    not read (the merge of B-bounds, docs/proposals/solver-limits.md §10, the rule of MBE-1 there:
    they count only the solves a curve's points use). A state in
    which an FCV of either cut passes more than its setpoint is one the rules never reach, and is
    read for nothing (AC-1 for every FCV held, the review of B1-2). The design's guard on a
    one-sided switch at such a point (stand only where the other cut cannot move) is not built:
    it rested on a premise the review's pins refute (§6.2)."""
    floor = limit.floor
    assert floor is not None
    net = built.network
    suction, discharge = net.node_index[forced.suction], net.node_index[forced.discharge]
    held = tuple(
        sorted(
            {
                c.component_id
                for bound in (limit, floor)
                for c, cap in bound.elements
                if c.kind == "fcv" and cap > 0.0
            }
        )
    )
    solves: HeldSolves = {} if held_solves is None else held_solves

    def states() -> Iterator[OuterLoopResult]:
        """The states in the order they are read, each solved only once it is reached."""
        if outer.converged:
            yield outer
        if held:
            yield _held_solve(
                built, forced, q, held, solves, tolerance=tolerance, max_iterations=max_iterations
            )

    for state in states():
        if not state.converged or forced.link_index in state.gga.starved_links:
            continue
        head = float(state.gga.heads[discharge] - state.gga.heads[suction])
        if not math.isfinite(head):
            continue
        if not all(_fcv_passes_at_most(built, state, state.controls[cid]) for cid in held):
            continue  # a state the rules never reach: no finding (AC-1)
        up = _side_ray(built, state, forced, limit, head, 1, checks)
        if up is None:
            continue
        down = _side_ray(built, state, forced, floor, head, -1, checks)
        if down is None:
            continue
        named = sorted({c.component_id: c for c in [*up[0], *down[0]]}.values(), key=_by_id_of)
        kinds = [kind for kind in RULES if any(c.kind == kind for c in named)]
        rules = "; ".join(RULES[kind] for kind in kinds)
        w = forced.words
        reason = PointReason(
            "valve_at_switch",
            tuple(c.component_id for c in named),
            open_head=head,
            open_head_bound="both",
        )
        them = "it" if len(named) == 1 else "them"  # one element both ways: J2 (BC-R5)
        message = (
            f"the {w.head} across the {w.noun} is undetermined: at this flow, both the flow limit "
            f"and its floor, any {w.head} across the {w.noun} holds: {up[1]} could hold any "
            f"{w.head} across the {w.noun} at or above {head:.6g} m, and {down[1]} any at or "
            f"below it ({rules}), and no reservoir or reference node fixes the pressure between "
            f"{them} and the {w.noun}"
        )
        return _Solved(None, "switch", message, reason=reason)
    return None


def _by_id_of(control: Control) -> str:
    return control.component_id


PointKind = Literal["head", "switch", "not_converged", "starved", "free_level", "closed_off"]


@dataclass(frozen=True)
class _Solved:
    """What one solve of a point gives (``_read``)."""

    head: float | None
    """EGL(discharge) − EGL(suction), m, when it is determined."""
    kind: PointKind
    """'head'; 'switch': a steady state with a valve in series at its switch (no other start
    changes it); 'not_converged'; 'starved': the forced flow passes nowhere; 'free_level': a
    side on a free level while it carries flow; 'closed_off': a side closed off."""
    detail: str = ""
    """'switch': why the head is undetermined (a valve at its switch, ``_at_switch``, or the
    elements across the cut closed at the limit, ``_closed_at_limit``); 'not_converged': the
    outer loop's message."""
    closing: tuple[Control, ...] = ()
    """'starved', 'free_level', 'closed_off': the elements the status rules closed around the
    pump's sides."""
    reason: PointReason | None = None
    """'switch', 'not_converged': ``detail`` as data (``_message`` builds the others')."""
    suction_egl: float | None = None
    """'head': EGL at the suction, m, where its level is determined (not on a floating
    section, not closed off); None otherwise."""
    kept_switch: KeptSwitch | None = None
    """'head': a control valve in series at its switch whose claim the move engine refused
    (``_at_switch``, ``KeptSwitch``)."""


def _read(
    built: BuiltNetwork,
    forced: Forced,
    q: float,
    outer: OuterLoopResult,
    checks: "_Checks | None" = None,
) -> _Solved:
    """The head of the point at flow q from one solve with the forced element carrying q, or
    why it has none (module docstring). ``checks``: the moves the point's tests may still check
    (``MOVE_CHECKS``; a fresh budget where None)."""
    net = built.network
    suction, discharge = net.node_index[forced.suction], net.node_index[forced.discharge]
    if not outer.converged:
        named = tuple(outer.oscillating_components)
        key = net.links[forced.link_index].key
        if forced.pump_id is None and key in named:  # a station's virtual link: its pumps
            named = tuple(sorted({*named, *forced.ids} - {key}))
        reason = PointReason("not_converged", named)
        return _Solved(None, "not_converged", outer.message, reason=reason)
    gga = outer.gga
    starved = forced.link_index in gga.starved_links
    floating = {v: i for i, nodes in enumerate(gga.floating_sections) for v in nodes}
    free_level = floating.get(suction) != floating.get(discharge)
    head = float(gga.heads[discharge] - gga.heads[suction])
    if not math.isfinite(head) and q == 0.0:
        section, shift = closed_off_sections(built, gga, outer.states)
        if suction in section and section[suction] == section.get(discharge):
            head = shift[discharge] - shift[suction]
    if not starved and not free_level and math.isfinite(head):
        switch = _at_switch(built, outer, forced, q, head, _Checks() if checks is None else checks)
        if switch is None or isinstance(switch, KeptSwitch):
            h_s = float(gga.heads[suction])
            level = math.isfinite(h_s) and suction not in floating
            return _Solved(head, "head", suction_egl=h_s if level else None, kept_switch=switch)
        return _Solved(None, "switch", switch[0], reason=switch[1])
    closing = tuple(_closing(built, outer, forced))
    if starved:
        return _Solved(None, "starved", closing=closing)
    return _Solved(None, "free_level" if math.isfinite(head) else "closed_off", closing=closing)


def _held_open_switch(
    built: BuiltNetwork,
    forced: Forced,
    q: float,
    limit: FlowLimit,
    *,
    tolerance: float,
    max_iterations: int,
    checks: "_Checks",
    held_solves: HeldSolves | None = None,
) -> _Solved | None:
    """A point at the limit, or at its floor (``_at_limit``), whose FCV across the cut sits at
    its switch, else None. Where the cut is the least, every steady state there passes each FCV
    of the cut at its setpoint, where the rules turn an open FCV active as soon as its solved
    flow reaches its setpoint (``fcv_status``, with no tolerance) and an active one beside the
    forced flow is starved: from every start the FCV may end closed, though it passes the flow.
    So each FCV of the cut is held open in turn (``status.initial_controls``), every other
    element following its rules from the initial state: if the network then carries the flow
    while the FCV passes its setpoint (``_fcv_at_setpoint``), with a determined head or another
    valve at its switch (``_read``), that state is one the rules allow, and the FCV is at its
    switch where nothing fixes the pressure between it and the pump (``_switch_message``). Where
    the move engine refuses that claim (something may bound the pressure the FCV frees, so that
    only a segment of heads holds, or the move takes more than the point's ``checks``;
    docs/proposals/solver-limits.md §6.1 B2-5), that state's head
    is the point's, the FCV kept (``KeptSwitch``): it is a steady state the rules allow, where
    the point would otherwise keep a result with no head. A held FCV can pass more than its
    setpoint, a state the rules never reach: what is read there, another valve at its switch
    included, is no finding, and the next FCV of the cut is tried (the review of 2026-11-26,
    AC-1; docs/proposals/open-defects-2.md §7). To 1.6.6 that arose where the cut was not the
    least (``flow_limit`` took the smaller of two cuts, an upper bound, not the most any steady
    state carries); since 1.6.7 the cut is the least (docs/proposals/solver-limits.md §6.2 B1-1),
    and the guard stays where a parallel element of it closes. A network that carries no steady
    state there even so (a PRV beyond the FCV that passes nothing) keeps its result. Each held
    state is the point's ``_held_solve``: where ``_both_ways`` held the same FCV first
    (``held_solves``, the point's), its solve is read again, not run again."""
    solves: HeldSolves = {} if held_solves is None else held_solves
    for control, capacity in limit.elements:
        if control.kind != "fcv" or capacity <= 0.0:
            continue
        held = _held_solve(
            built,
            forced,
            q,
            (control.component_id,),
            solves,
            tolerance=tolerance,
            max_iterations=max_iterations,
        )
        read = _read(built, forced, q, held, checks)
        if read.kind not in ("head", "switch") or not _fcv_at_setpoint(built, held, control):
            continue  # no steady state, or the held FCV open above its setpoint: none to read
        if read.head is None:  # 'switch': another valve at its switch in a state the rules allow
            return read
        what = f"FCV '{control.component_id}' passes exactly its setpoint flow"
        switch = _switch_message(built, held, forced, control, what, read.head, checks)
        if isinstance(switch, KeptSwitch):
            return dataclasses.replace(read, kept_switch=switch)
        if switch is not None:
            return _Solved(None, "switch", switch[0], reason=switch[1])
    return None


# --------------------------------------------------------------------------- B-closed: anchors


ANCHOR_SOLVES = 64
"""The most anchored solves (``_anchored_closed_cut``) the anchor probes of one API request run
together (``AnchorAllowance``), past which a probe refuses and its point keeps its result
(docs/proposals/solver-limits.md §6.3 B-closed, as built; its review's BC-R1: per request, so
that a /pump-group-curve's duty, grid and limit points share it, not per curve call). Measured:
a probe that claims needs at most 27 on the build ('lower' 27, 'upper' 22, over the
measurement's sweeps and the review's 40 networks, both OpenBLAS kernels, after the second
review's fixes), a 'both' 1 or 2; the prototype v6 needed up to 35 (the review's random closed
cuts), before a level within Htol of one tried counted as tried (the second review's BC2-A8);
64 is the next power of two above the most measured, a designers' bound like ``MOVE_CHECKS``
(reversible under CLAUDE.md D14). At the
schema's 1,000 components an anchored solve took about 42 to 84 ms (measured), and every one
checks the request's time budget."""

LEVEL_REACH = 1000.0
"""m: the farthest a probe's search for a level moves the held port, × max(1, |the level it starts
from| × ``LEVEL_REACH_RATE``): the level probe's farthest level (TSD §10.4), with which the
design's level probes certified each claim (docs/proposals/solver-limits.md §6.3)."""
LEVEL_REACH_RATE = 1.0e-3
"""Per m: the level probe's span grows with the level it starts from past
``LEVEL_REACH`` / ``LEVEL_REACH_RATE`` = 10⁶ m (TSD §10.4)."""


@dataclass
class AnchorAllowance:
    """The anchored solves one API request's anchor probes may still run (``ANCHOR_SOLVES``;
    ``anchor_allowance``), counted in the order the probes run (``AnchorProbes.run``), so the
    same request refuses the same probes on every host."""

    solves: int = ANCHOR_SOLVES
    spent: int = 0
    """The anchored solves the request's probes have run."""


_anchors: ContextVar[AnchorAllowance | None] = ContextVar("anchor_allowance", default=None)


@contextmanager
def anchor_allowance() -> Iterator[AnchorAllowance]:
    """The anchor probes run inside, one API request's (``workers.run_solve`` enters it beside
    the request's time budget) or one curve's (``system_curve``,
    ``pump_groups.group_system_curve``), share one ``AnchorAllowance``; one entered inside
    another shares the outer one, so that one request is bounded once. Outside any (a bare
    ``system_curve_points``, scripts) each call's probes get one of their own."""
    outer = _anchors.get()
    if outer is not None:
        yield outer
        return
    allowance = AnchorAllowance()
    token = _anchors.set(allowance)
    try:
        yield allowance
    finally:
        _anchors.reset(token)


@dataclass(frozen=True)
class _Pinned:
    """One anchored solve (``_anchored_closed_cut``): the freed port held at a level."""

    t: float
    """The level in the head's orientation: +level for the discharge, −level for the suction,
    so that the head across the forced element grows with t one for one."""
    outer: OuterLoopResult
    verdict: Literal["holds", "fails", "unknown"]
    """'holds': converged, the held port passing at most the solve's flow tolerance
    (``_flow_tolerance``: what the status rules call no flow); 'fails': converged passing more,
    or ended on an inner solve with no steady state whose cause lies wholly in the freed part
    (isolated or disconnected nodes, a starved link, an imbalance where nothing fixes the
    pressure) and the loop closed no element beside it that its own assigned flow would open
    (``_loop_closed``); 'unknown': ended without converging otherwise."""
    head: float
    """EGL(discharge) − EGL(suction), m (nan: not converged)."""

    @property
    def holds(self) -> bool:
        return self.verdict == "holds"


def _pin(built: BuiltNetwork, node: int, level: float) -> BuiltNetwork:
    """``built`` with node ``node`` a fixed-head node at ``level`` m, as a reservoir would hold
    it (a copy of the node list; the links, whose branch laws the solves set, shared)."""
    net = built.network
    nodes = list(net.nodes)
    nodes[node] = dataclasses.replace(nodes[node], fixed_head=level)
    return dataclasses.replace(
        built, network=SolverNetwork(nodes, net.links, net.node_index, net.flags)
    )


def _interior(built: BuiltNetwork) -> frozenset[int]:
    """The nodes every link of which is held closed (``BuiltNetwork.held_closed``): a pump
    station's own interior in its group system curve's network (CLAUDE.md D21), isolated in every
    solve whatever the levels (the review of B-closed, BC-R9); none for a pump's."""
    if not built.held_closed:
        return frozenset()
    net = built.network
    touched: dict[int, bool] = {}
    for link in net.links:
        inside = link.index in built.held_closed
        for v in (link.start, link.end):
            touched[v] = touched.get(v, True) and inside
    return frozenset(v for v, inside in touched.items() if inside)


def _loop_closed(built: BuiltNetwork, state: OuterLoopResult, nodes: Collection[int]) -> bool:
    """Whether an anchored solve that ended without converging (``state``) did so because the loop
    closed an element that its level does not keep closed: a part of its statuses (``_parts``)
    that no fixed level reaches (``_anchored``), holding one of ``nodes`` (what its last inner
    solve reports: isolated nodes, disconnected sections, a starved link's ports, undetermined
    nodes) and taking or giving assigned flow, more than the solve's flow tolerance net, is
    joined to a part whose level is fixed by a closed element, not one the user closed, a pump
    station's own link (``BuiltNetwork.held_closed``) nor an FCV of setpoint 0
    (``_shut_at_zero``), that the part's flow would cross forward and that the part's own
    pressure, which nothing fixes, would open: a check or relief valve, a pump, an FCV of a
    setpoint, a PSV holding its inlet or a PRV its outlet inside the part (``fcv_status``,
    ``psv_status``, ``prv_status``, the check valve's and the pump's rules: each opens once the
    head across it, inlet to outlet, is forward, the part's side free to move). Such an end is no
    showing that the level fails: the level is unknown (``_anchored_closed_cut``). An element
    closed between such a part and another part that nothing fixes either (a pocket that a PSV
    closed by its rule cuts off in turn) is not counted: what keeps it closed lies beyond it. The
    second review of B-closed, BC2-A1: with a supply passing an FCV set to its flow into the freed
    suction side, the loop of 1.6.6 closed the FCV at some levels ("… fix the same flow …", a
    state that exists, not one that does not), each such level read as failing, and the halving
    placed false feet, 101.78 m where heads down to 55.3 m held, in a hand-built network and 11
    of the review's 5,000 random ones; G2b's levels below its foot, where VP, a PSV whose inlet
    lies on the held side, closes by its rule and cuts off D1, still fail."""
    net = built.network
    labels = _parts(built, state.states)
    fixed = _anchored(built, state.states, labels)
    tolerance = _flow_tolerance(state)
    by_link = {c.link: c for c in state.controls.values()}
    for part in sorted({int(labels[v]) for v in nodes} - fixed):
        need = math.fsum(node.demand for node in net.nodes if int(labels[node.index]) == part)
        if abs(need) <= tolerance:
            continue  # no assigned flow of its own: no flow to open anything
        for link, mode in zip(net.links, state.states, strict=True):
            outlet = int(labels[link.end]) == part
            inlet = int(labels[link.start]) == part
            if outlet == inlet or mode.mode is not LinkMode.CLOSED:
                continue
            if int(labels[link.start if outlet else link.end]) not in fixed:
                continue  # its other side is free too: what keeps it closed lies beyond it
            control = by_link.get(link.index)
            if (
                control is None
                or control.fixed
                or link.index in built.held_closed
                or _shut_at_zero(built, control, tolerance)
                or (need > 0.0) != outlet  # the flow would cross it in reverse: kept closed
            ):
                continue
            if control.kind in ("check", "relief", "pump", "fcv") or (
                control.kind == ("prv" if outlet else "psv")
            ):
                return True  # the part's own pressure would open it: the loop's, not the level's
    return False


def _switch_levels(
    built: BuiltNetwork, forced: Forced, node: int, p: _Pinned, sign: int
) -> list[tuple[float, str]]:
    """Levels (in ``t``) at which an element bordering the held node's part in ``p``'s state,
    its far side in a part whose level is fixed without the hold (``_anchored``), or a PRV or PSV
    whose held port lies inside it, reaches its switch with the part shifted as a whole: the far
    side's head reached by the near port; a held port's setting head (``setpoint_head``)
    reached. With each, the element's id. Each is derived from a setting, an elevation and a
    solved head; none is typed in."""
    net = built.network
    heads, flows = p.outer.gga.heads, p.outer.gga.flows
    labels = _parts(built, p.outer.states)
    fixed = _anchored(built, p.outer.states, labels)
    part = int(labels[node])
    found: list[tuple[float, str]] = []

    def reach(v: int, target: float, cid: str) -> None:
        h = float(heads[v])
        if math.isfinite(h) and math.isfinite(target):
            found.append((p.t + sign * (target - h), cid))

    for cid, c in sorted(p.outer.controls.items()):
        if c.link == forced.link_index:
            continue
        link = net.links[c.link]
        a, b = int(labels[link.start]) == part, int(labels[link.end]) == part
        if not (a or b):
            continue
        if c.kind in ("prv", "psv"):
            data = built.valves[cid]
            v = net.node_index[data.outlet if c.kind == "prv" else data.inlet]
            if int(labels[v]) == part:
                reach(v, setpoint_head(built, data, flows), cid)
        if a != b:
            near, far = (link.start, link.end) if a else (link.end, link.start)
            if int(labels[far]) in fixed:
                reach(near, float(heads[far]), cid)
    return found


def _held_state(built: BuiltNetwork, state: OuterLoopResult, named: Sequence[Control]) -> str:
    """How the elements a probe's closed cut names stand in ``state``, the anchored solve it
    reads (``_anchored_closed_cut``): as ``_closed_state`` words them (open at zero flow, or a
    PRV or PSV at its setting), or closed by their rules. An FCV of setpoint 0
    (``_shut_at_zero``) active at it is worded as open at zero flow: its rule turns it active
    at once where it is open at zero flow (``fcv_status``: Q >= Q_set), it passing nothing
    either way, so that a point reads the same where the point's own solve converged with it
    open (``_both_ways``) and where only an anchored one did (the review of B-closed, BC-R7)."""
    tolerance = _flow_tolerance(state)
    shut = [c for c in named if c.status is Status.CLOSED]
    rest = [
        dataclasses.replace(c, status=Status.OPEN)
        if c.status is Status.ACTIVE and _shut_at_zero(built, c, tolerance)
        else c
        for c in named
        if c.status is not Status.CLOSED
    ]
    if not shut:
        return _closed_state(rest)
    rules = "its rule" if len(shut) == 1 else "their rules"
    if not rest:
        return f"with {'it' if len(shut) == 1 else 'them'} closed by {rules}"
    # some closed by their rules and some not: each named, as ``_closed_state`` names a mixed
    # state (the second review of B-closed, W2: 'with it open at zero flow, and check valve …'
    # named neither)
    opened = [c for c in rest if c.status is not Status.ACTIVE]
    held = [c for c in rest if c.status is Status.ACTIVE]
    stands = [
        *([f"{_names(opened)} open at zero flow"] if opened else []),
        *(
            [
                f"{_names(held)} at {'its setting' if len(held) == 1 else 'their settings'}, "
                "passing no flow"
            ]
            if held
            else []
        ),
    ]
    return f"with {' and '.join(stands)}, and {_names(shut)} closed by {rules}"


def _anchored_closed_cut(
    built: BuiltNetwork,
    forced: Forced,
    q: float,
    bound: FlowLimit,
    direction: Literal[1, -1],
    outer: OuterLoopResult,
    *,
    tolerance: float,
    max_iterations: int,
    checks: _Checks,
    allowance: AnchorAllowance,
    floor_too: bool = False,
    known: tuple[float, float] | None = None,
) -> _Solved | None:
    """A point at a bound (the flow limit, ``direction`` +1, or its floor, −1) whose solve
    converged from no start, where the bound's cut passes nothing: why its head is undetermined,
    in words and as data, where that is shown, else None, the point keeping its result
    (docs/proposals/solver-limits.md §6.3 B-closed; CLAUDE.md D10: a claim must be shown). There
    the status rules close the cut and leave a side of the pump with no fixed pressure, where
    the forced and assigned flows meet, so no solve converges. With the cut closed in the last
    solve's statuses (``outer``), exactly one port of the pump must lie in a part that no fixed
    head reaches (``_anchored``), the other anchored; that port is held at fixed levels as a
    reservoir would hold it (``_pin``), each a solve of the network with the forced flow from the
    initial state (``run_outer_loop`` with no search for a first crossing and no run again with
    bridge steps, ``search=False``, ``bridges``: so a curve's ``status.SearchAllowance`` and the
    ``status.RerunBound`` of the request or call are neither spent, read, counted nor ended by
    them, their ``status.RerunRole`` 'finding' never read, and a level the loop of 1.6.6 cannot
    settle is no finding). A level holds where the solve converges with the
    held port passing no flow to within the solve's flow tolerance, Qtol or its resolution
    (``_flow_tolerance``, what the status rules and ``_passes_nothing`` call no flow): that state
    is a steady state of the network without the hold. A level fails where the solve converges
    with the held port passing more, or ends on an inner solve with no steady state whose cause
    (isolated or disconnected nodes, a starved link, an imbalance where nothing fixes the
    pressure) lies wholly in the freed part, a pump station's own interior aside (``_interior``),
    and the loop closed no element between it and a fixed level that its own assigned flow
    would open (``_loop_closed``; the second review of B-closed, BC2-A1: an FCV the loop closed
    beside the supply it passes is no such cause); any other end is unknown, and the probe
    refuses at once.

    The levels tried: the port's own elevation first; then the levels at which an element
    bordering the held part, or a PRV or PSV inside it, reaches its switch (``_switch_levels``),
    the median untried one in the bracket first (bisection); where none is left, levels doubling
    from D6's least allowance, 0.01 m, within the level probe's farthest, ``LEVEL_REACH`` × max(1,
    |t₀|·``LEVEL_REACH_RATE``) from the port's elevation t₀ (TSD §10.4); a level within Htol of
    one tried counts as tried. From the first
    level that holds, the move engine (``_moves_freely``) must show the bound's ray on its cut,
    closed in that state (each of its elements passing no flow there); where it also shows the
    other ray, on the same cut, or at a floor equal to the limit on the floor's cut, closed (as
    ``_both_ways`` reads it), and no level tried failed or ended unknown, any head holds
    ('both'), its open head the lowest level at which an element named sits at its switch and
    both rays still show (else the state found). Otherwise, but never at a floor equal to the
    limit (both ports may move there, so a held level that fails says nothing about the head:
    the design's gen_floor seed 1025), the foot: the lowest level that holds, found by halving
    between it and the highest that fails before it (searched for by switch levels, then levels
    doubling from D6's allowance of the holding head within ``LEVEL_REACH`` × max(1,
    |head|·``LEVEL_REACH_RATE``)) to within D6's allowance (0.5 % of the head or 0.01 m: in the
    held port's level, which the head follows one for one while the port passes nothing), the
    message quoting that gap and what the failing level showed (the flow the port takes and its
    solve's own head, or that an assigned flow cannot be carried), the bound's ray shown again
    from the foot's state ('lower' at the limit, 'upper' at the floor). Below the foot nothing
    holds: at the bound the cut passes nothing out of the freed part, every element bordering it
    can only pass more into it as its level falls, and every PSV inside it less, so the flow the
    held port must take only grows past one level that fails; a failing level beyond a holding one
    (the flow not monotone) refuses. A known steady state at this flow (``known``: a pump group's
    duty, its rise and its allowance) past the foot refuses too, as ``_closed_at_limit`` refuses it.

    The elements named: the cut's with a port in the freed part, else (a cut element beside a
    pocket) those with a port in a part nothing fixes, in id order; at a floor equal to the
    limit, each cut's for its own side. The probe's solves share the request's
    ``allowance`` (``ANCHOR_SOLVES``) and its time budget, and the moves its rays check the
    point's ``checks`` (``MOVE_CHECKS``)."""
    if not bound.elements or any(capacity != 0.0 for _, capacity in bound.elements):
        return None
    net = built.network
    discharge, suction = net.node_index[forced.discharge], net.node_index[forced.suction]
    trial = list(outer.states)
    for c, _ in bound.elements:
        trial[c.link] = CLOSED
    labels = _parts(built, trial)
    anchored = _anchored(built, trial, labels)
    free = [v for v in (discharge, suction) if int(labels[v]) not in anchored]
    if len(free) != 1:
        return None  # both ports, or neither, with no fixed level: no single port to hold
    node = free[0]
    part = int(labels[node])  # the freed part, in the last solve's statuses with the cut closed
    sign = 1 if node == discharge else -1  # t = sign·level grows with the head across the pump
    incident = [link for link in net.links if node in (link.start, link.end)]
    interior = _interior(built)
    tried: dict[float, _Pinned] = {}
    d = direction

    def allowed(h: float) -> float:
        """D6's allowance on a head (0.5 % of it or 0.01 m)."""
        return max(D6_RTOL * abs(h), D6_HEAD_FLOOR)

    def near(t: float) -> _Pinned | None:
        """The level tried within Htol of ``t``, if any."""
        return next((s for s in tried.values() if abs(s.t - t) <= HTOL), None)

    def at(t: float) -> _Pinned | None:
        """The network with the port held at level t (in ``t``), solved; None past the
        request's allowance."""
        seen = near(t)
        if seen is not None:
            return seen
        if allowance.spent >= allowance.solves:
            return None
        allowance.spent += 1
        held = _pin(built, node, sign * t)
        state = run_outer_loop(
            held,
            tolerance=tolerance,
            max_iterations=max_iterations,
            forced_flows=forced.pumps(q),
            forced_links=forced.links(q),
            search=False,
            bridges=BridgeSteps(take=False),
            # Read for a claim, never a later solve's start: 'finding', which counts for nothing
            # and is never left out; with ``bridges`` given, steps 1 to 3 alone run, so it takes
            # no run again and the bound is not read (status.RerunRole; the merge of B-closed
            # and F4-F1)
            rerun="finding",
        )
        verdict: Literal["holds", "fails", "unknown"]
        if state.converged:
            flows = state.gga.flows
            x = math.fsum(
                float(flows[k.index]) if k.end == node else -float(flows[k.index]) for k in incident
            )
            verdict = "holds" if abs(x) <= _flow_tolerance(state) else "fails"
            head = float(state.gga.heads[discharge] - state.gga.heads[suction])
        else:
            # no steady state in the statuses the rules reached: a level that does not hold
            # where what has none lies in the freed part (its balance broken at this level) and
            # the loop closed no element beside it that its own flow would open
            # (``_loop_closed``: the second review's BC2-A1), else no finding (elsewhere in the
            # network no level would help)
            last = state.residual_solve
            where = [
                v
                for v in (
                    *last.isolated_nodes,
                    *(v for section in last.disconnected_sections for v in section),
                    *(
                        v
                        for k in last.starved_links
                        for v in (net.links[k].start, net.links[k].end)
                    ),
                    *(last.undetermined_nodes if last.undetermined_imbalance != 0.0 else []),
                )
                if v not in interior
            ]
            inside = (
                bool(where)
                and all(int(labels[v]) == part for v in where)
                and not _loop_closed(held, state, where)
            )
            verdict, head = ("fails" if inside else "unknown"), math.nan
        pinned = _Pinned(t, state, verdict, head)
        tried[t] = pinned
        return pinned

    def closed(state: OuterLoopResult, cut: FlowLimit) -> _ClosedCut | None:
        """``state`` with every element of ``cut`` closed, where each passes no flow there
        and that leaves a port of the pump with no fixed level; ``named`` the elements with a
        port in such a part, else in a part nothing fixes (a pocket beside it), in id order."""
        tol = _flow_tolerance(state)
        across = tuple(state.controls[c.component_id] for c, _ in cut.elements)
        if not across or any(abs(float(state.gga.flows[c.link])) > tol for c in across):
            return None
        tr = list(state.states)
        for c in across:
            tr[c.link] = CLOSED
        lab = _parts(built, tr)
        fixed = _anchored(built, tr, lab)
        cut_off = frozenset({int(lab[discharge]), int(lab[suction])} - fixed)
        if not cut_off:
            return None
        ends = {
            c.component_id: {int(lab[net.links[c.link].start]), int(lab[net.links[c.link].end])}
            for c in across
        }
        ordered = sorted(across, key=_by_id_of)
        named = tuple(c for c in ordered if ends[c.component_id] & cut_off) or tuple(
            c for c in ordered if ends[c.component_id] - fixed
        )
        return _ClosedCut(tr, lab, cut_off, across, named)

    def rays(p: _Pinned) -> tuple[bool, bool, tuple[Control, ...], tuple[Control, ...]]:
        """Whether the bound's cut, closed in ``p``'s state, frees the held port's part to move
        the bound's way, and whether it (at a floor equal to the limit, the floor's cut) frees
        a part to move the other way, with the elements each names."""
        state = p.outer
        mine = closed(state, bound)
        if mine is None or int(mine.labels[node]) not in mine.cut_off or not mine.named:
            return False, False, (), ()
        held = {c.link: Status.CLOSED for c in mine.across}
        if not _moves_freely(
            built, state, forced, mine.trial, mine.labels, mine.cut_off, held, d, checks
        ):
            return False, False, mine.named, ()
        if not floor_too:
            back = _moves_freely(
                built, state, forced, mine.trial, mine.labels, mine.cut_off, held, -d, checks
            )
            return True, back, mine.named, mine.named
        assert bound.floor is not None
        other = closed(state, bound.floor)  # the other way is the floor's cut's (``_both_ways``)
        if other is None or not other.named:
            return True, False, mine.named, ()
        held = {c.link: Status.CLOSED for c in other.across}
        back = _moves_freely(
            built, state, forced, other.trial, other.labels, other.cut_off, held, -d, checks
        )
        return True, back, mine.named, other.named

    def candidates(low: float | None, high: float | None) -> list[float]:
        """Untried switch levels of every converged state, strictly between ``low`` and
        ``high`` (in the bound's orientation; None: unbounded), in that order."""
        found = {
            t
            for s in tried.values()
            if s.outer.converged
            for t, _ in _switch_levels(built, forced, node, s, sign)
            if near(t) is None
            and (low is None or (t - low) * d > 0)
            and (high is None or (high - t) * d > 0)
        }
        return sorted(found, key=lambda t: t * d)

    def bracket() -> tuple[_Pinned | None, _Pinned | None, bool]:
        """The holding level nearest the other way (``hi``), the failing level nearest it from
        the other way (``lo``), and whether every failing level lies the other way of every
        holding one (the held port's flow monotone in its level)."""
        holds = [s for s in tried.values() if s.holds]
        fails = [s for s in tried.values() if s.verdict == "fails"]
        hi = min(holds, key=lambda s: s.t * d) if holds else None
        lo = max(fails, key=lambda s: s.t * d) if fails else None
        return hi, lo, hi is None or lo is None or (hi.t - lo.t) * d > 0

    # 1. a level that holds: the port's elevation, then switch levels (bisected) the bound's way,
    # then levels doubling from D6's least allowance within the level probe's farthest
    t0 = sign * net.nodes[node].elevation
    reach = LEVEL_REACH * max(1.0, abs(t0) * LEVEL_REACH_RATE)  # the level probe's (TSD §10.4)
    k = 0
    step = at(t0)
    while True:
        if step is None or step.verdict == "unknown":
            return None  # past the allowance, or a level the loop cannot settle
        hi, lo, monotone = bracket()
        if not monotone:
            return None
        if hi is not None:
            break
        ahead = candidates(lo.t if lo is not None else t0, None)
        if ahead:
            step = at(ahead[len(ahead) // 2])
        else:
            gap = D6_HEAD_FLOOR * 2.0**k
            if gap > reach:
                return None  # no level holds within the level probe's span
            step = at((lo.t if lo is not None else t0) + d * gap)
            k += 1
    up, down, named, other = rays(hi)
    if not up or not named:
        return None  # no ray the bound's way
    w = forced.words
    port = f"the {w.noun}'s {w.outlet if node == discharge else w.inlet}"
    held_at = f"with {port} held at a fixed level, as a reservoir would hold it"
    if down:
        if lo is not None:
            return None  # a level failed: not every head holds
        # the witness: the lowest level (the bound's way) at which a named element sits at its
        # switch, where it holds and shows both rays; else the state found
        ids = {c.component_id for c in (*named, *other)}
        for t in sorted(
            {t for t, cid in _switch_levels(built, forced, node, hi, sign) if cid in ids},
            key=lambda t: t * d,
        ):
            step = at(t)
            if step is None:
                break
            if not step.holds:
                return None  # a level failed, or ended unknown: not shown that every head holds
            u2, d2, n2, o2 = rays(step)
            if u2 and d2 and n2:
                hi, named, other = step, n2, o2
                break
        both = sorted({c.component_id: c for c in (*named, *other)}.values(), key=_by_id_of)
        kinds = [kind for kind in RULES if any(c.kind == kind for c in both)]
        rules = "; ".join(RULES[kind] for kind in kinds)
        them = "it" if len(both) == 1 else "them"
        state = hi.outer
        side = (
            f"closed, {_names(list(named))} (passing no flow, {_held_state(built, state, named)})"
        )
        if floor_too:
            ways = (
                f"both the flow limit and its floor, any {w.head} across the {w.noun} holds: "
                f"{side} could hold any {w.head} across the {w.noun} at or above "
                f"{hi.head:.6g} m, and closed, {_names(list(other))} (passing no flow, "
                f"{_held_state(built, state, other)}) any at or below it"
            )
        else:
            ways = (
                f"{'the flow limit' if d == 1 else 'the floor'}, any {w.head} across the "
                f"{w.noun} holds: {side} could hold any {w.head} across the {w.noun} at or "
                f"above {hi.head:.6g} m and any at or below it"
            )
        message = (
            f"the {w.head} across the {w.noun} is undetermined: at this flow, {ways} ({rules}), "
            f"and no reservoir or reference node fixes the pressure between {them} and the "
            f"{w.noun} (no solve from the network's starts converged here: {held_at}, no flow "
            f"enters or leaves the network there at a {w.head} across the {w.noun} of "
            f"{hi.head:.6g} m)"
        )
        reason = PointReason(
            "valve_at_switch",
            tuple(c.component_id for c in both),
            open_head=hi.head,
            open_head_bound="both",
        )
        return _Solved(None, "switch", message, reason=reason)
    if floor_too:
        return None  # one-sided at a floor equal to the limit: heads the other way may hold
    # 2. the foot: switch levels bisected the other way, levels doubling from D6's allowance
    # within the level probe's farthest (TSD §10.4), then halving to D6's allowance at the foot
    span = LEVEL_REACH * max(1.0, abs(hi.head) * LEVEL_REACH_RATE)
    start, first = hi.t, allowed(hi.head)
    k = 0
    while True:
        hi, lo, monotone = bracket()
        assert hi is not None
        if not monotone:
            return None
        between = candidates(lo.t if lo is not None else None, hi.t)
        if between:
            step = at(between[len(between) // 2])
        elif lo is None:
            gap = first * 2.0**k
            if gap > span:
                return None  # no level fails within the level probe's span
            step = at(start - d * gap)
            k += 1
        elif abs(hi.t - lo.t) > allowed(hi.head):
            step = at(0.5 * (hi.t + lo.t))
        else:
            break
        if step is None or step.verdict == "unknown":
            return None
    assert lo is not None
    up, _, named, _ = rays(hi)
    if not up or not named:
        return None  # no ray the bound's way from the foot
    if known is not None and not (
        known[0] >= hi.head - known[1] if d == 1 else known[0] <= hi.head + known[1]
    ):  # a steady state known at this flow lies past the foot: as ``_closed_at_limit``'s test
        return None
    kinds = [kind for kind in RULES if any(c.kind == kind for c in named)]
    rules = "; ".join(RULES[kind] for kind in kinds)
    verb, it, holds, them = (
        ("passes", "it", "holds", "it") if len(named) == 1 else ("pass", "they", "hold", "them")
    )
    where, side = ("the flow limit", "above") if d == 1 else ("the floor", "below")
    # the failing level by what its solve showed (the second review of B-closed, BC2-A3 and W1):
    # the held port's level the halving ends on, within D6's allowance of the foot's (the head
    # follows the level one for one only while the port passes nothing); converged, the flow
    # the port takes and that solve's own head, else that an assigned flow cannot be carried
    gap = sign * (lo.t - hi.t)
    shown = (
        f"some does, at a {w.head} across the {w.noun} of {lo.head:.6g} m"
        if lo.outer.converged
        else "an assigned flow cannot be carried"
    )
    # ``_closed_at_limit``'s sentence but for "so it could also be closed": closed by their
    # rules here, the elements may already be (G2b's V1 at its foot)
    message = (
        f"the {w.head} across the {w.noun} is undetermined: at this flow, {where}, "
        f"{_names(list(named))} {verb} no flow ({rules}); closed, {it} {holds} any {w.head} "
        f"across the {w.noun} at or {side} {hi.head:.6g} m, and no reservoir or reference node "
        f"fixes the pressure between {them} and the {w.noun} (no solve from the network's "
        f"starts converged here: {held_at}, no flow enters or leaves the network there at a "
        f"{w.head} across the {w.noun} of {hi.head:.6g} m, and with {port} held "
        f"{abs(gap):.6g} m {'higher' if gap > 0 else 'lower'}, within {D6_RTOL * 100:g} % or "
        f"{D6_HEAD_FLOOR:g} m of that {w.head}, {shown})"
    )
    reason = PointReason(
        "valve_at_switch",
        tuple(c.component_id for c in named),
        open_head=hi.head,
        open_head_bound="lower" if d == 1 else "upper",
    )
    return _Solved(None, "switch", message, reason=reason)


@dataclass(frozen=True)
class _Probe:
    """A point's anchor probe, waiting (``AnchorProbes``): the point (``points[index]``) and
    ``_anchored_closed_cut``'s arguments."""

    points: list["SystemCurvePointResult"]
    index: int
    built: BuiltNetwork
    forced: Forced
    q: float
    bound: FlowLimit
    direction: Literal[1, -1]
    outer: OuterLoopResult
    tolerance: float
    max_iterations: int
    checks: _Checks
    floor_too: bool
    known: tuple[float, float] | None


class AnchorProbes:
    """The anchor probes of one request's curve points (``_anchored_closed_cut``), run after
    every other point of the request has its result (``run``; the review of B-closed, BC-R3): a
    probe's anchored solves take time from the request's budget, and run where they are met a
    probe at a curve's floor or a group's duty point, solved first, could leave the points after
    it not computed, heads among them. Run last, a probe changes no other point: its solves are
    never a later point's start, its branch laws never a later solve's, and a deadline met in a
    probe leaves its point, and the points of the probes after it, as they were solved (not
    converged)."""

    def __init__(self) -> None:
        self._waiting: list[_Probe] = []

    def add(self, probe: _Probe) -> None:
        self._waiting.append(probe)

    def run(self) -> None:
        """Each waiting probe, in flow order (in the order met at one flow), its point replaced
        by its finding where it has one, sharing the request's ``AnchorAllowance`` (one of
        their own outside a request), while the request's time budget lasts: a deadline met
        in a probe ends the run, every point it has not replaced keeping its result; a client
        that goes cancels the request (``SolveCancelledError``)."""
        waiting, self._waiting = sorted(self._waiting, key=lambda p: p.q), []
        if not waiting:
            return
        allowance = _anchors.get() or AnchorAllowance()
        for probe in waiting:
            try:
                solved = _anchored_closed_cut(
                    probe.built,
                    probe.forced,
                    probe.q,
                    probe.bound,
                    probe.direction,
                    probe.outer,
                    tolerance=probe.tolerance,
                    max_iterations=probe.max_iterations,
                    checks=probe.checks,
                    allowance=allowance,
                    floor_too=probe.floor_too,
                    known=probe.known,
                )
            except SolveDeadlineError:
                return  # the request's budget ran out: the points keep their results
            if solved is not None and solved.reason is not None:
                probe.points[probe.index] = SystemCurvePointResult(
                    probe.q, None, False, solved.detail, solved.reason
                )


def _never_words(never: Sequence[str]) -> str:
    """'' or the check valves no head opens that are in the way (``never_in_the_way``), and why."""
    if not never:
        return ""
    if len(never) == 1:
        return (
            f" and check valve '{never[0]}', whose cracking head is above the largest "
            "floating-point number, so that no head opens it"
        )
    return (
        f" and check valves {_quoted(never)}, whose cracking heads are above the largest "
        "floating-point number, so that no head opens them"
    )


def _message(
    q: float,
    solved: _Solved,
    way_through: bool,
    warm: SystemCurveStart | None,
    opened: bool,
    w: Words = PUMP_WORDS,
    never: Sequence[str] = (),
) -> tuple[str, PointReason]:
    """Why a point has no head, in words and as data (module docstring). ``warm``: the solution
    the point was first solved from, if any (it was always solved from the initial state too,
    unless its flow has no way through); ``opened``: also from the initial state with the
    control valves open; ``never``: the check valves no head opens that leave the flow no way
    through (``never_in_the_way``)."""
    if solved.kind in ("switch", "not_converged"):
        assert solved.reason is not None  # built with the detail (``_read``)
        if solved.kind == "switch":
            return solved.detail, solved.reason
        return f"not converged: {solved.detail}", solved.reason
    if not way_through:
        return (
            f"the flow has no way through: a side of the {w.noun} reaches no reservoir or "
            f"reference node, nor the {w.noun}'s other side, through elements that can open "
            f"(every element but those closed by a status the user set{_never_words(never)})"
        ) + (
            f"; at zero flow the {w.head} across the {w.noun} is undetermined"
            if q == 0.0
            else ", so no steady state carries it"
        ), PointReason("no_way_through", tuple(never))
    closing = list(solved.closing)
    named = tuple(c.component_id for c in closing)  # as ``_names(closing)`` names them
    if solved.kind == "starved":
        if closing:
            kinds = [kind for kind in RULES if any(c.kind == kind for c in closing)]
            what = (
                f"the status rules close {_names(closing)}, which leaves a side of the {w.noun} "
                "with no way to a reservoir or reference node ("
                + "; ".join(RULES[kind] for kind in kinds)
                + ")"
            )
        else:
            what = (
                f"the status rules leave a side of the {w.noun} with no way to a reservoir or "
                "reference node"
            )
        starts: list[SystemCurveStart] = [warm] if warm else []
        starts.append("initial")
        if opened:
            starts.append("initial_open")
        words = [_STARTS[start] for start in starts]
        tried = ", ".join(words[:-1]) + (" or " if len(words) > 1 else "") + words[-1]
        return (
            f"no steady state found that carries this flow: {what}; none is found from {tried}",
            PointReason("no_steady_state_found", named, starts_tried=tuple(starts)),
        )
    verb = "closes" if len(closing) == 1 else "close"
    if solved.kind == "free_level":
        by = f", closed off by {_names(closing)}," if closing else ""
        return (
            f"the {w.head} across the {w.noun} is undetermined: a side of the {w.noun}{by} is in "
            "a part of the network that carries flow but reaches no reservoir or reference "
            "node, so nothing fixes its pressure level"
        ), PointReason("free_level", named)
    where = " at zero flow" if q == 0.0 else ""
    by = (
        f"{_names(closing)} {verb} off a side of the {w.noun}"
        if closing
        else f"a side of the {w.noun} is closed off"
    )
    return (
        f"the {w.head} across the {w.noun} is undetermined{where}: {by}, and no reservoir or "
        "reference node fixes the pressure in the part closed off"
    ), PointReason("closed_off", named)


def first_start(
    built: BuiltNetwork,
    element: "str | Forced",
    q: float,
    *,
    warm: OuterLoopResult,
    tolerance: float,
    max_iterations: int,
) -> tuple[float | None, str]:
    """A point's first start alone (``system_curve_points`` without its retries): the network
    solved once with the forced element carrying q, warm from ``warm``, and its head, or None and
    why it has none, in words. Read only for a pump group's system duty check's words, never as a
    point's start, it runs again with bridge steps wherever it fails so, the bound on the run
    again ended or not, and counts for nothing there (``status.RerunRole`` 'finding', F4-F1)."""
    forced = _forced(built, element)
    outer = run_outer_loop(
        built,
        tolerance=tolerance,
        max_iterations=max_iterations,
        forced_flows=forced.pumps(q),
        warm=warm,
        forced_links=forced.links(q),
        rerun="finding",
    )
    solved = _read(built, forced, q, outer)
    if solved.head is not None:
        return solved.head, ""
    w = forced.words
    why = {
        "switch": solved.detail,
        "not_converged": f"not converged: {solved.detail}",
        "starved": f"the forced flow passes nowhere: a side of the {w.noun} has no way to a "
        "reservoir or reference node",
        "free_level": f"a side of the {w.noun} is in a part of the network that carries flow but "
        "reaches no reservoir or reference node",
        "closed_off": f"a side of the {w.noun} is closed off",
    }
    return None, why.get(solved.kind, solved.kind)


def system_curve_points(
    built: BuiltNetwork,
    element: "str | Forced",
    flows: Sequence[float],
    *,
    tolerance: float,
    max_iterations: int,
    warm: OuterLoopResult | None = None,
    p_atm: float | None = None,
    known: tuple[float, float, float] | None = None,
    rerun: RerunRole = "answer",
    probes: AnchorProbes | None = None,
    anchor: bool = True,
) -> list[SystemCurvePointResult]:
    """Solve the network with pump ``element`` (an id) replaced by each fixed flow (module
    docstring), or with a pump station's virtual link carrying it (``Forced``, CLAUDE.md D21).

    Each point starts from the last converged point (or from ``warm``, a converged solve of
    the same network, for the first): its flows, statuses and branch losses (continuation
    along the curve, ``status._warm_start``). A point that does not converge from there is
    solved again from the network's initial state. A point that then has no head, while the
    forced flow has a way through (``has_way_through``) and no valve in series sits at its
    switch, is solved again from the initial state (if it did not start there) and from it
    with the control valves open (``status.initial_controls``, when a control valve is
    active), and the first of these that gives a head or finds a valve at its switch is used;
    when none does, the point keeps the result it had, unless its flow is the limit of a cut
    of FCVs and one of them, held open, sits at its switch (``_held_open_switch``); a point
    beyond ``flow_limit``, or below its floor (zero flow included), is not, since no steady state
    carries it.
    A point at the limit that has a head, where every element across the cut passes nothing
    that way and closing them leaves nothing fixing the pressure between them and the pump, nor
    anything that moves with it changing its status, has an undetermined head instead, any
    higher one holding (``_closed_at_limit``), unless heads below it may hold too, or its head
    lies above ``known``'s by more than its allowance: a flow, a head and D6's allowance there
    that a steady state is known to have (a pump group's duty, the case's own rise,
    ``pump_groups``), read at a point at the same limit as that flow.
    The next point
    continues from the result used (not from a solve with an FCV held open). A point below the
    floor or beyond the limit takes no run again with bridge steps either: its solves are
    'outside' (``status.RerunRole``, F4-F1); its held-open solves are 'finding' (``_held_solve``),
    as its anchor probe's are, which take no run again at all (``_anchored_closed_cut``); the
    others are ``rerun`` ('answer'; 'aside' for a pump group's duty point, solved before its
    grid: the review of F4-F1, F-1). The outer loop
    applies its own branch laws to the network, so one built network serves every point.
    With ``p_atm`` (Pa absolute) and the fluid's vapor pressure, a point with a head also gets
    the NPSHa at the pump's suction (``npsh.npsh_available``, as the solve's).

    A point at the limit, or its floor, that has not converged from any start, where the cut
    passes nothing, is probed with the pump's freed port held at fixed levels
    (``_anchored_closed_cut``; docs/proposals/solver-limits.md §6.3 B-closed) after every other
    point: with ``probes``, after every other point of the caller's request, which runs them
    (``AnchorProbes.run``); else after this call's own points. ``anchor`` False makes no probe:
    /solve's own curves (``solve_project``) keep only the points with a head, so a probe's
    finding would be thrown away and only its time spent (the review of B-closed, BC-R2)."""
    forced = _forced(built, element)
    p_vap = built.fluid.vapor_pressure
    suction_z = built.network.nodes[built.network.node_index[forced.suction]].elevation

    def npsha(solved: _Solved) -> float | None:
        if p_atm is None or p_vap is None or solved.suction_egl is None:
            return None
        return npsh_available(
            solved.suction_egl, suction_z, p_atm, p_vap, built.fluid.density, built.g
        )

    way_through = has_way_through(built, forced)
    never = never_in_the_way(built, forced)
    try:  # a curve reached after the request's budget ran out computes nothing, its bounds too
        check_budget()
        limit = flow_limit(built, forced) if way_through else FlowLimit(math.inf, (), 0)
    except SolveDeadlineError as exc:
        return _not_computed(flows, exc)
    can_open = any(
        isinstance(v.component, ControlValve) and v.component.status == "active"
        for v in built.valves.values()
    )
    points: list[SystemCurvePointResult] = []
    waiting = AnchorProbes() if probes is None else probes
    previous = warm
    for i, q in enumerate(flows):
        pumps, links = forced.pumps(float(q)), forced.links(float(q))
        warm_start: SystemCurveStart | None = (
            None if previous is None else "solve" if previous is warm else "previous_point"
        )
        opened = False
        probe: tuple[FlowLimit, Literal[1, -1], bool] | None = None
        checks = _Checks()  # the moves this point's tests may check (MOVE_CHECKS)
        below = _below_floor(float(q), limit)
        beyond = below or _beyond_limit(float(q), limit)  # no steady state carries it
        # Outside the window no run again with bridge steps (status.RerunRole; F4-F1)
        role: RerunRole = "outside" if beyond else rerun
        try:
            outer = run_outer_loop(
                built,
                tolerance=tolerance,
                max_iterations=max_iterations,
                forced_flows=pumps,
                warm=previous,
                forced_links=links,
                rerun=role,
            )
            cold = warm_start is None
            if not outer.converged and not cold:
                outer = run_outer_loop(
                    built,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    forced_flows=pumps,
                    forced_links=links,
                    rerun=role,
                )
                cold = True
            solved = _read(built, forced, q, outer, checks)
            found = ("head", "switch")  # a head, or the finding that it is undetermined
            retry = way_through and not beyond and solved.kind not in found
            if retry and not cold:
                again = run_outer_loop(
                    built,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    forced_flows=pumps,
                    forced_links=links,
                    rerun=rerun,
                )
                read = _read(built, forced, q, again, checks)
                if read.kind in found:
                    outer, solved, retry = again, read, False
            if retry and can_open:
                start_open = run_outer_loop(
                    built,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    forced_flows=pumps,
                    open_valves=True,
                    forced_links=links,
                    rerun=rerun,
                )
                opened = True
                read = _read(built, forced, q, start_open, checks)
                if read.kind in found:
                    outer, solved, retry = start_open, read, False
            floor = limit.floor
            at = next((b for b in (limit, floor) if b and _at_limit(float(q), b)), None)
            held: HeldSolves = {}  # this point's solves with FCVs held open (``_held_solve``)
            both = (
                _both_ways(
                    built,
                    forced,
                    float(q),
                    limit,
                    outer,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    checks=checks,
                    held_solves=held,
                )
                if floor is not None and at is limit and _at_limit(float(q), floor)
                else None
            )
            if both is not None:  # the next point continues from ``outer``
                solved = both
            elif retry and at is not None:
                switch = _held_open_switch(
                    built,
                    forced,
                    float(q),
                    at,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    checks=checks,
                    held_solves=held,
                )
                if switch is None and solved.kind == "not_converged" and anchor:
                    # converged from no start: the anchor probe, after every other point
                    floor_too = floor is not None and at is limit and _at_limit(float(q), floor)
                    probe = (at, 1 if at is limit else -1, floor_too)
                solved = switch or solved  # the next point continues from ``outer``
            elif at is not None and solved.head is not None:
                bounds: tuple[tuple[FlowLimit | None, Literal[1, -1]], ...] = (
                    (limit, 1),
                    (floor, -1),  # the floor's mirror (docs/proposals/solver-limits.md §6.2 B1-3)
                )
                for bound, direction in bounds:
                    if bound is None or not _at_limit(float(q), bound):
                        continue
                    rise = known[1:] if known and _at_limit(known[0], bound) else None
                    closed = _closed_at_limit(
                        built, outer, forced, bound, solved.head, rise, checks, direction
                    )
                    if closed is not None:  # the next point continues from ``outer``
                        solved = _Solved(None, "switch", closed[0], reason=closed[1])
                        break
        except SolveDeadlineError as exc:
            # The request's time budget ran out: the remaining points are not computed (a
            # client disconnect, SolveCancelledError, stops the whole request instead).
            points += _not_computed(flows[i:], exc)
            break
        if outer.converged:
            previous = outer
        if solved.head is not None:
            points.append(
                SystemCurvePointResult(
                    float(q),
                    solved.head,
                    True,
                    "",
                    npsh_available=npsha(solved),
                    kept_switch=solved.kept_switch,
                )
            )
        else:
            words = forced.words
            message, reason = (
                _message(q, solved, way_through, warm_start, opened, words, never)
                if not beyond or solved.kind == "switch"
                else _below_message(limit.floor, words)
                if below and limit.floor is not None
                else _beyond_message(limit, words)
            )
            points.append(SystemCurvePointResult(float(q), None, False, message, reason))
            if probe is not None:
                cut, way, both_bounds = probe
                waiting.add(
                    _Probe(
                        points,
                        len(points) - 1,
                        built,
                        forced,
                        float(q),
                        cut,
                        way,
                        outer,
                        tolerance,
                        max_iterations,
                        checks,
                        both_bounds,
                        known[1:] if known and _at_limit(known[0], cut) else None,
                    )
                )
    if probes is None:
        waiting.run()
    return points


def _not_computed(flows: Sequence[float], exc: SolveDeadlineError) -> list[SystemCurvePointResult]:
    """The points at ``flows`` once the request's time budget has run out (``budget.py``)."""
    skipped = PointReason("not_computed")
    return [
        SystemCurvePointResult(float(q), None, False, f"not computed: {exc}", skipped)
        for q in flows
    ]


def limit_flows(
    built: BuiltNetwork,
    element: "str | Forced",
    flows: Sequence[float],
    flow_min: float,
    flow_max: float,
) -> list[float]:
    """The flows where a system curve's range beyond the limit, or below its floor, begins
    (``flow_limit``; docs/proposals/open-defects-2.md §3 C3), in flow order: each bound that is
    positive and finite (``_at_limit``'s), lies inside (flow_min, flow_max] and is at none of
    ``flows`` (``_at_limit``, so no grid point already stands for it), and lies in the window
    between the floor and the limit: the limit only where it is not below the floor, the floor
    only where it is not beyond the limit, each by the margin its own point is refused by
    (``_below_floor``, ``_beyond_limit``). Where the floor lies above the limit no forced flow has
    a steady state, and a point at either would only repeat the refusal every grid point gives
    (the review of 2026-11-26: 29 of the corpus's 272 limit points so); a floor equal to the
    limit, to within the margin a grid flow is matched by (``_at_limit``, so also where rounding
    puts them an ulp apart), is one point, at the limit's flow. Empty without a way through, and
    where the request's time budget runs out before the bounds are known (``budget.py``: the
    curve's points not reached say so, and a limit point's flow is a bound, so none is placed;
    a client disconnect, SolveCancelledError, stops the whole request)."""
    if not has_way_through(built, element):
        return []
    try:
        limit = flow_limit(built, element)
    except SolveDeadlineError:
        return []
    found: list[float] = []
    for bound in (limit, limit.floor):
        if bound is None or not (0.0 < bound.flow < math.inf and flow_min < bound.flow <= flow_max):
            continue
        if _below_floor(bound.flow, limit) or _beyond_limit(bound.flow, limit):
            continue  # outside the window: no steady state carries it
        if any(_at_limit(float(q), bound) for q in [*flows, *found]):
            continue  # a grid point, or the limit's own point, already stands for it
        found.append(bound.flow)
    return sorted(found)


@dataclass(frozen=True)
class SystemCurve:
    pump_id: str
    points: list[SystemCurvePointResult]
    flow_min: float
    flow_max: float
    limit_points: list[SystemCurvePointResult] = field(default_factory=list)
    """The points at the flow limit and at its floor (``limit_flows``), in flow order, each
    solved alone after the grid from the network's initial state (C3); empty otherwise."""


@flow_limits()  # the pump's bounds, computed once for the grid and its limit points
@rerun_bound("call")  # status.RerunBound: the call's own outside a request (F4-F1)
@anchor_allowance()  # the anchored solves of the curve's probes, one allowance (B-closed)
def system_curve(
    project: Project,
    pump_id: str,
    *,
    flow_min: float = 0.0,
    flow_max: float | None = None,
    num_points: int = 41,
) -> SystemCurve:
    """The system curve of one pump at ``num_points`` evenly spaced flows, and its limit
    points: where the range beyond the flow limit, or below its floor, begins inside the range
    and the window between them, at no grid flow (``limit_flows``), one point each, solved after
    the grid from the network's initial state (no warm start), so every grid point is what the
    grid alone gives (C3). Its solves share the request's bound on the run again with bridge
    steps, or outside a request one of the call's own (``status.rerun_bound``, F4-F1), so a bare
    curve is the app's. A point's anchor probe runs after every grid and limit point
    (``AnchorProbes``; docs/proposals/solver-limits.md §6.3 B-closed).

    Raises ``PumpNotFoundError`` for an unknown pump id (checked first), then ``TopologyError``
    / ``FluidError`` as a solve would, and ``FlowRangeError`` when flow_max <= flow_min."""
    find_pump(project, pump_id)
    built = build_network(project, fluid_properties(project.fluid))
    upper = flow_max if flow_max is not None else default_flow_max(built, pump_id)
    if not upper > flow_min:
        raise FlowRangeError(
            "the flow range is empty: flowMax (given, or 1.2 x the pump curve's largest flow x "
            "the speed ratio by default) must be above flowMin"
        )
    options = project.settings.solver_options
    flows = curve_flows(flow_min, upper, num_points)
    p_atm = atmospheric_pressure(project)[0]
    probes = AnchorProbes()  # run after every other point (B-closed, the review's BC-R3)
    with search_allowance(num_points):  # status.SearchAllowance
        points = system_curve_points(
            built,
            pump_id,
            flows,
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            p_atm=p_atm,
            probes=probes,
        )
        alone = [
            system_curve_points(
                built,
                pump_id,
                [q],
                tolerance=options.tolerance,
                max_iterations=options.max_iterations,
                p_atm=p_atm,
                probes=probes,
            )
            for q in limit_flows(built, pump_id, flows, flow_min, upper)
        ]
    probes.run()  # its solves search for no first crossing: outside the allowance alike
    limit_points = [point for one in alone for point in one]
    return SystemCurve(pump_id, points, flow_min, upper, limit_points)
