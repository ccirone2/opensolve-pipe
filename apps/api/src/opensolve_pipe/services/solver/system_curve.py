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
draining); a point at the limit is also solved with each FCV of the cut held open, to find
whether it sits at its switch (``_held_open_switch``), and one at the limit with a head, where
every element across the cut passes nothing that way, is tested for those elements closed
(``_closed_at_limit``, docs/proposals/loose-ends.md §2 SC-3; ``_close_cut``, ``_free_to_move``).
A point with no head says which
case it is and why (``SystemCurvePointResult.message``), and the same as data (``.reason``: the
case's code with the ids and numbers the message quotes, built with it, ``PointReason``):

- no way through: a side of the pump reaches no reservoir or reference node, nor the pump's
  other side, through elements that statuses set by the user leave open, so no steady state
  carries a forced flow (at zero flow the head is undetermined); no other start is tried;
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
  higher head, so nothing fixes the pressure between it and the pump; or, at the flow limit,
  every element across the cut passes no flow (a check valve, an FCV with nothing to pass, open
  at zero flow; a PRV or PSV at its setting), where closed it could also hold any higher head,
  nothing else fixes that pressure and nothing it moves changes its status (where heads below
  the one solved may hold too, a part of the pump's side bounded only by elements passing
  nothing, the point keeps the head as solved);
- not converged, with the outer loop's message.

Points not reached before a request's time budget runs out (``budget.py``) have no head
either, and say so.

Default flow range: 0 to 1.2 × the largest flow of the pump curve's points × the speed ratio s
(the curve's flow range at the operating speed, by the affinity laws, plus 20 %); for a
speed-controlled pump, s is its ``speed`` field, its maximum speed.
"""

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ...models.api import SystemCurveReason, SystemCurveStart
from ...models.components import ControlValve, Pump
from ...models.project import Project
from ..fluids import fluid_properties
from .budget import SolveDeadlineError
from .builder import BuiltNetwork, build_network
from .gga import CONTINUITY_ATOL, CONTINUITY_RTOL, solve_gga
from .network import CLOSED, NORMAL, LinkMode, LinkState
from .npsh import atmospheric_pressure, npsh_available
from .status import (
    HTOL,
    KIND_NAMES,
    QTOL,
    RULES,
    Control,
    OuterLoopResult,
    Status,
    _closed_bound,
    active_state,
    closed_off_sections,
    initial_controls,
    run_outer_loop,
    search_allowance,
    setpoint_head,
)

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
    limit with every element across the cut passing no flow, the solve's, with them open at zero
    flow or at their settings (``_closed_at_limit``)."""
    open_head_bound: Literal["lower", "upper"] | None = None
    """'valve_at_switch': 'lower' where the message says 'at or above' the open head, 'upper'
    where it says 'at or below' (``_head_side``; 'lower' for ``_closed_at_limit``)."""
    starts_tried: tuple[SystemCurveStart, ...] = ()
    """'no_steady_state_found': the starts the message lists, in its order (``_STARTS``)."""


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


def has_way_through(built: BuiltNetwork, element: "str | Forced") -> bool:
    """Whether a forced flow through the pump can pass for some statuses: both of its sides
    reach a reservoir or reference node, or each other, through the network's links other than
    the pump's own, leaving out those that a status set by the user closes (a pump 'off', a
    valve 'isolated', 'locked_closed' or 'failed_closed'). Every other element can open. An
    assigned-flow node is no way through: it fixes a flow, not a pressure (TSD §4.8), so a side
    that reaches only such nodes has no head at the one flow they could take, and no steady
    state at any other. For a pump station (``Forced``), the links inside it are held closed
    (``BuiltNetwork.held_closed``) and never open, and its sides are its inlet's and outlet's."""
    net = built.network
    forced = _forced(built, element)
    blocked = (
        {
            control.link
            for control in initial_controls(built, forced.pumps(0.0)).values()
            if control.fixed and control.status is Status.CLOSED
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
    """An upper bound on the forced flow that any steady state carries (``flow_limit``), with
    the lower bound that assigned flows can set (``floor``, the same fields)."""

    flow: float
    """m³/s: the capacity of the cut found, with the assigned flows it counts; inf when every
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


def flow_limit(built: BuiltNetwork, element: "str | Forced") -> FlowLimit:
    """An upper bound on the forced flow through the pump in any steady state the status rules
    allow, by the max-flow min-cut theorem (Ford, L. R., and D. R. Fulkerson, "Maximal flow
    through a network", Canadian Journal of Mathematics 8, 1956, 399-404): the flow from the
    pump's discharge back to its suction, through the network and the fixed-head nodes (joined
    in one node: reservoirs and reference nodes supply or take any flow), is at most the
    capacity of any cut between them. Capacities, from the status rules (``status``): an FCV
    the rules govern passes at most its setpoint forward and no reverse flow (``fcv_status``:
    open below it, active at it, closed on reverse flow); a check valve, PRV, PSV or pump they
    govern passes no reverse flow; a pipe, branch leg, open isolation valve or element a status
    set by the user holds open passes any flow either way; one it holds closed passes none. The
    cuts tried are the nodes the discharge reaches through unlimited ways and the nodes that
    reach the suction so; the smaller is returned.

    Assigned flows (TSD §4.8) are fixed supplies and demands: a flow with them exists only if
    the net supply inside every node set S is at most the capacity leaving S (Gale, D., "A
    theorem on flows in networks", Pacific Journal of Mathematics 7(2), 1957, 1073-1082). The
    forced flow Q is a supply at the discharge and a demand at the suction, an assigned flow d
    a demand at its node, and the joined fixed-head node supplies the net of all of them, Σd.
    For S, the discharge's side (the suction outside it): Q − Σ_{d in S} d + [fixed heads in S]
    Σd ≤ capacity out of S. For the suction's side T, with S its complement: Q ≤ capacity into
    T − Σ_{d in T} d + [fixed heads in T] Σd. So a demand on the pump's side of a cut that no
    fixed head reaches takes part of the forced flow, and one beyond it adds to what the cut must
    pass.

    The same condition read the other way bounds Q from below (``FlowLimit.floor``): the net
    supply inside S is also at least minus the capacity entering it. The cuts tried are the
    nodes that reach the discharge through unlimited ways (S: Q ≥ Σ_{d in S} d − [fixed heads in
    S] Σd − capacity into S) and the nodes the suction reaches so (T: Q ≥ [fixed heads in T] Σd
    − Σ_{d in T} d − capacity out of T), each with the pump's other port outside it and a
    limited element across it; the larger is the floor. A demand on the discharge's side that a
    one-way element keeps every fixed head from feeding, or a supply on the suction's side that
    one keeps from draining, passes only through the pump. Without assigned flows no floor is
    above zero, and none is computed.

    For a pump station (``Forced``, CLAUDE.md D21) the station's outlet D and inlet S take the
    discharge's and suction's places, and the links inside it, held closed
    (``BuiltNetwork.held_closed``), pass nothing."""
    net = built.network
    forced = _forced(built, element)
    controls = {c.link: c for c in initial_controls(built, forced.pumps(0.0)).values()}
    hub = len(net.nodes)  # every reservoir and reference node
    ahead: list[list[int]] = [[] for _ in range(hub + 1)]
    behind: list[list[int]] = [[] for _ in range(hub + 1)]
    limited: list[tuple[int, int, float, Control]] = []  # (from, to, capacity, element)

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

    suction, discharge = net.node_index[forced.suction], net.node_index[forced.discharge]
    demands = {node.index: node.demand for node in net.nodes if node.demand != 0.0}
    total = math.fsum(demands.values())
    floor: FlowLimit | None = None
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
            counted = [v for v in demands if hub in side or v in side]
            if other in side or not across or not counted:
                continue
            inside = math.fsum(d for v, d in demands.items() if v in side)
            least = sign * (inside - (total if hub in side else 0.0)) - math.fsum(
                cap for cap, _ in across
            )
            if least > 0.0 and (floor is None or least > floor.flow):
                elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
                nodes = tuple(sorted({net.nodes[v].component_id for v in counted}))
                floor = FlowLimit(least, elements, len(side), nodes)
    best = FlowLimit(math.inf, (), 0, floor=floor)
    reached = reach(discharge, ahead)  # the discharge's side: limited arcs leave it
    reaching = reach(suction, behind)  # the suction's side: limited arcs enter it
    if suction in reached:
        return best
    for side, across, sign in (
        (reached, [(cap, c) for a, b, cap, c in limited if a in reached and b not in reached], 1),
        (
            reaching,
            [(cap, c) for a, b, cap, c in limited if a not in reaching and b in reaching],
            -1,
        ),
    ):
        capacity = math.fsum(cap for cap, _ in across)
        counted = [v for v in demands if hub in side or v in side]
        if counted:  # Gale's condition (docstring)
            inside = math.fsum(d for v, d in demands.items() if v in side)
            capacity += sign * (inside - (total if hub in side else 0.0))
        if across and capacity < best.flow:
            elements = tuple(sorted(((c, cap) for cap, c in across), key=_by_id))
            nodes = tuple(sorted({net.nodes[v].component_id for v in counted}))
            best = FlowLimit(capacity, elements, len(side), nodes, floor)
    return best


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
    """The elements the status rules closed (not a status set by the user) with a port in the
    closed-off or floating section of either side of the pump, in id order."""
    net = built.network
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
) -> tuple[str, PointReason] | None:
    """Why the head is undetermined, in words and as data, if nothing fixes the pressure
    between this open valve at its switch and the pump: the inner solve's test with the valve
    active (``GgaResult.undetermined_links``, as ``status._over_controlled`` makes it).
    Throttled, the valve loses more head than fully open: across the pump that is a higher head
    when the valve draws from the part of the network the discharge is in or delivers into the
    suction's (as a valve in series does), a lower one when it delivers into the discharge's
    part or draws from the suction's (a valve beside the pump feeding an assigned flow there,
    ``_head_side``)."""
    trial = list(outer.states)
    trial[control.link] = active_state(built, built.valves[control.component_id])
    check = solve_gga(built.network, trial, tolerance=1.0, max_iterations=0)
    if not {control.link, forced.link_index} <= set(check.undetermined_links):
        return None
    side = _head_side(built, trial, forced, control)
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
    built: BuiltNetwork, trial: Sequence[LinkState], forced: Forced, control: Control
) -> Literal["below", "above"]:
    """'below' when the valve delivers into the part of the network the pump's discharge is in,
    or draws from the suction's (the parts joined by NORMAL links in ``trial``), else 'above'
    (``_switch_message``)."""
    net = built.network
    labels = _parts(built, trial)
    link = net.links[control.link]  # inlet -> outlet
    inlet, outlet = int(labels[link.start]), int(labels[link.end])
    discharge = int(labels[net.node_index[forced.discharge]])
    suction = int(labels[net.node_index[forced.suction]])
    return "below" if outlet == discharge or inlet == suction else "above"


def _at_switch(
    built: BuiltNetwork, outer: OuterLoopResult, forced: Forced, q: float, head: float
) -> tuple[str, PointReason] | None:
    """Why a converged point's head is undetermined, in words and as data, if a control valve in
    series sits at its switch (module docstring), else None. An open FCV whose flow is its setpoint
    (``_fcv_at_setpoint``), an open PRV whose outlet EGL is its setpoint head, or an open PSV
    whose inlet EGL is (within Htol: the rules then hold for the active state too) passes the
    same flow when active, throttled, with any head across the pump at or above this one
    (``_switch_message``)."""
    if q == 0.0:  # a zero forced flow supplies nothing: no pressure between it and a valve
        return None
    flows, heads = outer.gga.flows, outer.gga.heads
    net = built.network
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
            switch = _switch_message(built, outer, forced, control, what, head)
            if switch is not None:
                return switch
    return None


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
    """The parts of the pump's suction and discharge that no reservoir or reference node is in."""
    across: tuple[Control, ...]
    named: tuple[Control, ...]
    """Those of ``across`` passing no flow open or at their setting, with a port in ``cut_off``,
    in id order (one its rule already closed stays closed)."""


def _close_cut(
    built: BuiltNetwork, outer: OuterLoopResult, forced: Forced, cut: FlowLimit
) -> _ClosedCut | None:
    """The solve's state with every element across ``cut`` closed, where each of them passes
    nothing that way (``flow_limit``'s capacity 0) and no flow (``_passes_nothing``) and that
    leaves the forced link where its flow and the assigned flows meet with no fixed pressure (the
    inner solve's test, ``GgaResult.undetermined_links``, as for a valve at its switch,
    ``_switch_message``), with an element to name; else None."""
    if not cut.elements or any(capacity != 0.0 for _, capacity in cut.elements):
        return None
    tolerance = _flow_tolerance(outer)
    across = tuple(outer.controls[c.component_id] for c, _ in cut.elements)
    if not all(_passes_nothing(outer, c, tolerance) for c in across):
        return None
    trial = list(outer.states)
    for c in across:
        trial[c.link] = CLOSED
    check = solve_gga(built.network, trial, tolerance=1.0, max_iterations=0)
    if forced.link_index not in check.undetermined_links:
        return None
    net = built.network
    labels = _parts(built, trial)
    fixed = {int(labels[node.index]) for node in net.nodes if node.fixed_head is not None}
    pump_side = {int(labels[net.node_index[k]]) for k in (forced.suction, forced.discharge)}
    cut_off = frozenset(pump_side - fixed)
    named = tuple(
        c
        for c in across
        if c.status is not Status.CLOSED
        and {int(labels[net.links[c.link].start]), int(labels[net.links[c.link].end])} & cut_off
    )
    if not named:
        return None
    return _ClosedCut(trial, labels, cut_off, across, named)


def _free_to_move(
    built: BuiltNetwork, outer: OuterLoopResult, forced: Forced, cut: _ClosedCut
) -> bool:
    """Whether, with the elements across the cut closed (``_close_cut``), each part it closes off
    can move any distance the way that raises the head across the pump (the discharge's part up,
    the suction's down) with every element's status rule (``status``, EPANET 2.2's on EGL,
    CLAUDE.md D9) keeping its status, so that every head at or above the solve's holds
    (docs/proposals/loose-ends.md §2 SC-3; the skeptics' review of 2026-11-28). Flows stay as
    solved (each part's are set by the forced and assigned flows), and a link with both ports in
    one part keeps the head across it. So the rules that can change are those of a PRV with its
    outlet in a rising part (open, it turns active at its setting) or a PSV with its inlet in a
    falling one, and of an element between two parts whose rule the move takes towards its
    switch: closed, one that opens once the head across it, inlet to outlet, rises (a check or
    relief valve, an FCV, or a pump as its gain falls; for a PRV or PSV, ``_closed_bound``'s
    bound on the side that moves); active, an FCV once that head falls, a PRV once its inlet falls
    and a PSV once its outlet rises; a speed-controlled pump holding its setpoint, either way.
    One that holds a part's level (an active PRV's outlet, an active PSV's inlet), a dead branch
    leg between two parts, or heads that are not known are taken as changing too: then
    only some of those heads hold (a segment, not a ray), and no one-sided bound says so. A
    status the user set never changes. The forced link and links held closed are no element's."""
    net = built.network
    labels = cut.labels
    discharge = int(labels[net.node_index[forced.discharge]])
    suction = int(labels[net.node_index[forced.suction]])
    if discharge == suction:
        return False
    sign = {part: 1 if part == discharge else -1 for part in cut.cut_off}
    heads, flows = outer.gga.heads, outer.gga.flows
    controls = {c.link: c for c in outer.controls.values()}
    across = {c.link for c in cut.across}
    for link in net.links:
        a = sign.get(int(labels[link.start]), 0)  # how the inlet's part moves
        b = sign.get(int(labels[link.end]), 0)  # how the outlet's part moves
        if (a, b) == (0, 0) or link.index == forced.link_index or link.index in built.held_closed:
            continue
        control = controls.get(link.index)
        if control is not None and control.fixed:
            continue
        same = a == b  # one part (the discharge's and the suction's move opposite ways)
        rises = not same and (a > 0 or b < 0)  # H_inlet − H_outlet may rise
        falls = not same and (a < 0 or b > 0)  # ... or fall
        if control is None:
            if same:
                continue  # a pipe or branch leg inside one part
            return False  # a dead branch leg between two parts
        status = Status.CLOSED if link.index in across else control.status
        kind = control.kind
        if status is Status.CLOSED and kind in ("prv", "psv"):
            data = built.valves[control.component_id]
            h1, h2 = float(heads[link.start]), float(heads[link.end])
            if same:
                if not h1 - h2 <= HTOL:  # opens, or turns active, at some level
                    return False
                continue
            if a != 0 and b != 0:
                return False
            unknown: Literal["inlet", "outlet"] = "inlet" if a != 0 else "outlet"
            known = h2 if a != 0 else h1
            hset = setpoint_head(built, data, flows)
            if not (math.isfinite(known) and math.isfinite(hset)):
                return False
            bound = _closed_bound(kind, unknown, known, hset)
            moves = a if a != 0 else b
            if bound is not None and (bound[0] == "upper") == (moves > 0):
                return False
        elif status is Status.CLOSED:
            if rises:  # check, relief, FCV: H1 − H2 rising; a pump: its gain falling
                return False
        elif status is Status.ACTIVE:
            if kind == "fcv" and falls:
                return False
            if kind == "prv" and (b != 0 or a < 0):
                return False
            if kind == "psv" and (a != 0 or b > 0):
                return False
            if kind == "pump" and not same:
                return False
        elif not same:
            return False  # open, or at its minimum speed: a NORMAL link, inside one part
        elif kind == "prv" and status is Status.OPEN and a > 0:
            return False  # its outlet rises to its setting
        elif kind == "psv" and status is Status.OPEN and a < 0:
            return False  # its inlet falls to its setting
    return True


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


_REOPENING = ("check", "fcv", "pump", "prv", "psv")
"""The kinds whose rule, open at zero flow, a lower head across the pump can only reopen by
moving their outlet down or their inlet up relative to the other (``_lower_may_hold``): a check
valve and an FCV pass forward flow, a pump delivers once its gain falls below its shutoff, an
open PRV or PSV passes flow from inlet to outlet. A relief valve, and a PRV or PSV active at its
setting, hold an absolute pressure; they are not reopened."""


def _lower_may_hold(
    built: BuiltNetwork, outer: OuterLoopResult, forced: Forced, cut: FlowLimit
) -> bool:
    """Whether a head across the pump below the solve's may hold at this flow too, every flow as
    solved (``_closed_at_limit``; docs/proposals/loose-ends.md §2 SC-3, the skeptics' second and
    third reviews of 2026-11-28 and 2026-11-29).

    The test starts from a trial of ``outer.states``. The elements across ``cut`` that pass no
    flow are held open at zero flow (NORMAL: a level on one side is then the level on the
    other, so each blocks the move that would make it pass flow, unless its far side can
    follow). Every other element that passes no flow is closed (``_flow_tolerance``; one whose
    status the user set keeps it, and links held closed stay closed). If a port of the pump then
    lies in a part whose level nothing fixes (``_anchored``: decided from the trial's parts, not
    from the inner solve's topology check, which stops at the first problem in link order and
    can list another valve; the skeptics' fourth review, 2026-11-29), that part is bounded only
    by elements that pass nothing, or by control valves holding a flow.

    That part could move: the discharge's part down, the suction's part up, which lowers the
    head. An anchored part (a reservoir, a reference node, or a head an active PRV or PSV holds
    against an anchored part) stays where it is. An element this trial closed that was open at
    zero flow, of a kind in ``_REOPENING``, is reopened (NORMAL) where that move would raise the
    head across it, inlet to outlet: it would pass flow, so it blocks the move. The test repeats
    until both ports' parts are anchored (no lower head holds, as far as such moves go) or
    nothing more reopens (a lower head may hold).

    Four conservative choices refuse some verticals that hold only upward (a refusal keeps the
    head as solved, 1.6.2's answer):
    - an element touching a part with neither of the pump's ports (a pocket, free to move
      either way) is left closed;
    - an element closed by its rule with some margin is left closed;
    - an element of a kind outside ``_REOPENING`` is left closed;
    - where the cut's elements, held open, join both of the pump's ports into one part that
      nothing fixes, the test refuses without reopening anything: the two moves contradict.
      A duty and a standby pump between the same headers, fed by an assigned supply, whose
      discharge's level is held only through a PSV and a check valve that pass nothing, loses
      a true vertical so (the anchor check of 2026-11-29).

    Examples it refuses: a second one-way element at zero flow that closes as the pump's other
    side moves, a pocket with nothing fixing it behind an element of the cut, and a floor equal
    to the limit that ``flow_limit``'s two cuts do not see. Examples it keeps vertical: a standby
    fed through a double check valve, or by a standby pump with its discharge check, where the
    second element reopens."""
    tolerance = _flow_tolerance(outer)
    flows = outer.gga.flows
    net = built.network
    across = {c.component_id for c, _ in cut.elements}
    trial = list(outer.states)
    reopening: list[Control] = []
    for c in outer.controls.values():
        if c.fixed or c.link in built.held_closed or abs(float(flows[c.link])) > tolerance:
            continue
        if c.component_id in across:
            if c.status is not Status.CLOSED:  # one its rule closed may move away from its far side
                trial[c.link] = NORMAL
        else:
            trial[c.link] = CLOSED
            if c.status is Status.OPEN and c.kind in _REOPENING:
                reopening.append(c)
    discharge, suction = net.node_index[forced.discharge], net.node_index[forced.suction]
    while True:
        labels = _parts(built, trial)
        fixed = _anchored(built, trial, labels)
        down, up = int(labels[discharge]), int(labels[suction])
        if down in fixed and up in fixed:
            return False  # the head across the pump is fixed
        if down == up:
            return True  # one part: taken as able to move
        move = dict.fromkeys(fixed, 0)
        if down not in fixed:
            move[down] = -1
        if up not in fixed:
            move[up] = 1
        opened = []
        for c in reopening:
            link = net.links[c.link]  # inlet -> outlet
            a, b = move.get(int(labels[link.start])), move.get(int(labels[link.end]))
            if a is not None and b is not None and a > b:  # the head across it would rise
                opened.append(c)
        if not opened:
            return True
        for c in opened:
            trial[c.link] = NORMAL
            reopening.remove(c)


def _closed_at_limit(
    built: BuiltNetwork,
    outer: OuterLoopResult,
    forced: Forced,
    limit: FlowLimit,
    head: float,
    known: tuple[float, float] | None = None,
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
    aside, is one of its elements (``flow_limit`` takes each side as what unlimited ways reach),
    so closing those may leave the pump's side of it with no fixed pressure, where the forced
    flow and the assigned flows meet (``_close_cut``). Where it does, and that side can move any
    distance the way that raises the head with no element changing its status
    (``_free_to_move``), every head across the pump at or above ``head`` holds too, so the bound
    is 'lower', as at a series FCV's switch. There is no finding where something else fixes that
    pressure, where some element bounds the move (a PRV passing an assigned supply into the
    discharge's side: only a segment of heads holds), or where heads below ``head`` may hold too
    (``_lower_may_hold``: a part of the pump's side bounded only by elements passing nothing, a
    floor equal to the limit among them; or ``known``, a head and D6's allowance that a steady
    state at this flow is known to have, below ``head`` by more than the allowance, the duty
    check's own test, ``pump_groups._on_vertical``: a pump group's duty, ``pump_groups``),
    which no one-sided bound says (the skeptics' reviews of 2026-11-28). The elements named are
    those passing no flow open or at their setting with a port on the pump's side so cut off, in
    id order (one its rule already closed stays closed at every higher head). A cut that holds an
    FCV passing its setpoint is ``_at_switch``'s and ``_held_open_switch``'s, not this."""
    cut = _close_cut(built, outer, forced, limit)
    if cut is None:
        return None
    if known is not None and not known[0] >= head - known[1]:
        return None  # a lower head holds there: the case's own solve has it
    if _lower_may_hold(built, outer, forced, limit):
        return None  # heads below the solve's may hold too, which no one-sided bound says
    if not _free_to_move(built, outer, forced, cut):
        return None
    named = list(cut.named)
    kinds = [kind for kind in RULES if any(c.kind == kind for c in named)]
    rules = "; ".join(RULES[kind] for kind in kinds)
    verb, it, them = ("passes", "it", "it") if len(named) == 1 else ("pass", "they", "them")
    opened = [c for c in named if c.status is Status.OPEN]
    held = [c for c in named if c.status is Status.ACTIVE]
    setting = "its setting" if len(held) == 1 else "their settings"
    if not held:
        state = f"with {them} open at zero flow"
    elif not opened:
        state = f"with {them} at {setting}, passing no flow"
    else:
        state = (
            f"with {_names(opened)} open at zero flow and {_names(held)} at {setting}, passing "
            "no flow"
        )
    w = forced.words
    reason = PointReason(
        "valve_at_switch",
        tuple(c.component_id for c in named),
        open_head=head,
        open_head_bound="lower",
    )
    return (
        f"the {w.head} across the {w.noun} is undetermined: at this flow, the flow limit, "
        f"{_names(named)} {verb} no flow ({rules}), so {it} could also be closed, with any "
        f"{w.head} across the {w.noun} at or above {head:.6g} m ({state}), "
        f"and no reservoir or reference node fixes the pressure between {them} and the {w.noun}"
    ), reason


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


def _read(built: BuiltNetwork, forced: Forced, q: float, outer: OuterLoopResult) -> _Solved:
    """The head of the point at flow q from one solve with the forced element carrying q, or
    why it has none (module docstring)."""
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
        switch = _at_switch(built, outer, forced, q, head)
        if switch is None:
            h_s = float(gga.heads[suction])
            level = math.isfinite(h_s) and suction not in floating
            return _Solved(head, "head", suction_egl=h_s if level else None)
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
    the cut is not the least (``flow_limit`` takes the smaller of two cuts, an upper bound, not
    the most any steady state carries), a held FCV can pass more than its setpoint, a state the
    rules never reach: what is read there, another valve at its switch included, is no finding,
    and the next FCV of the cut is tried (the review of 2026-11-26, AC-1; docs/proposals/
    open-defects-2.md §7). A network that carries no steady state there even so (a PRV beyond
    the FCV that passes nothing) keeps its result."""
    for control, capacity in limit.elements:
        if control.kind != "fcv" or capacity <= 0.0:
            continue
        held = run_outer_loop(
            built,
            tolerance=tolerance,
            max_iterations=max_iterations,
            forced_flows=forced.pumps(q),
            held_open=(control.component_id,),
            forced_links=forced.links(q),
        )
        read = _read(built, forced, q, held)
        if read.kind not in ("head", "switch") or not _fcv_at_setpoint(built, held, control):
            continue  # no steady state, or the held FCV open above its setpoint: none to read
        if read.head is None:  # 'switch': another valve at its switch in a state the rules allow
            return read
        what = f"FCV '{control.component_id}' passes exactly its setpoint flow"
        switch = _switch_message(built, held, forced, control, what, read.head)
        if switch is not None:
            return _Solved(None, "switch", switch[0], reason=switch[1])
    return None


def _message(
    q: float,
    solved: _Solved,
    way_through: bool,
    warm: SystemCurveStart | None,
    opened: bool,
    w: Words = PUMP_WORDS,
) -> tuple[str, PointReason]:
    """Why a point has no head, in words and as data (module docstring). ``warm``: the solution
    the point was first solved from, if any (it was always solved from the initial state too,
    unless its flow has no way through); ``opened``: also from the initial state with the
    control valves open."""
    if solved.kind in ("switch", "not_converged"):
        assert solved.reason is not None  # built with the detail (``_read``)
        if solved.kind == "switch":
            return solved.detail, solved.reason
        return f"not converged: {solved.detail}", solved.reason
    if not way_through:
        return (
            f"the flow has no way through: a side of the {w.noun} reaches no reservoir or "
            f"reference node, nor the {w.noun}'s other side, through elements that can open "
            "(every element but those closed by a status the user set)"
        ) + (
            f"; at zero flow the {w.head} across the {w.noun} is undetermined"
            if q == 0.0
            else ", so no steady state carries it"
        ), PointReason("no_way_through")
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
    why it has none, in words."""
    forced = _forced(built, element)
    outer = run_outer_loop(
        built,
        tolerance=tolerance,
        max_iterations=max_iterations,
        forced_flows=forced.pumps(q),
        warm=warm,
        forced_links=forced.links(q),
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
    of FCVs and one of them, held open, sits at its switch (``_held_open_switch``); a flowing
    point beyond ``flow_limit``, or below its floor, is not, since no steady state carries it.
    A point at the limit that has a head, where every element across the cut passes nothing
    that way and closing them leaves nothing fixing the pressure between them and the pump, nor
    anything that moves with it changing its status, has an undetermined head instead, any
    higher one holding (``_closed_at_limit``), unless heads below it may hold too, or its head
    lies above ``known``'s by more than its allowance: a flow, a head and D6's allowance there
    that a steady state is known to have (a pump group's duty, the case's own rise,
    ``pump_groups``), read at a point at the same limit as that flow.
    The next point
    continues from the result used (not from a solve with an FCV held open). The outer loop
    applies its own branch laws to the network, so one built network serves every point.
    With ``p_atm`` (Pa absolute) and the fluid's vapor pressure, a point with a head also gets
    the NPSHa at the pump's suction (``npsh.npsh_available``, as the solve's)."""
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
    limit = flow_limit(built, forced) if way_through else FlowLimit(math.inf, (), 0)
    can_open = any(
        isinstance(v.component, ControlValve) and v.component.status == "active"
        for v in built.valves.values()
    )
    points: list[SystemCurvePointResult] = []
    previous = warm
    for i, q in enumerate(flows):
        pumps, links = forced.pumps(float(q)), forced.links(float(q))
        warm_start: SystemCurveStart | None = (
            None if previous is None else "solve" if previous is warm else "previous_point"
        )
        opened = False
        below = _below_floor(float(q), limit)
        beyond = below or _beyond_limit(float(q), limit)  # no steady state carries it
        try:
            outer = run_outer_loop(
                built,
                tolerance=tolerance,
                max_iterations=max_iterations,
                forced_flows=pumps,
                warm=previous,
                forced_links=links,
            )
            cold = warm_start is None
            if not outer.converged and not cold:
                outer = run_outer_loop(
                    built,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    forced_flows=pumps,
                    forced_links=links,
                )
                cold = True
            solved = _read(built, forced, q, outer)
            found = ("head", "switch")  # a head, or the finding that it is undetermined
            retry = way_through and not beyond and solved.kind not in found
            if retry and not cold:
                again = run_outer_loop(
                    built,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                    forced_flows=pumps,
                    forced_links=links,
                )
                read = _read(built, forced, q, again)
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
                )
                opened = True
                read = _read(built, forced, q, start_open)
                if read.kind in found:
                    outer, solved, retry = start_open, read, False
            at = next((b for b in (limit, limit.floor) if b and _at_limit(float(q), b)), None)
            if retry and at is not None:
                switch = _held_open_switch(
                    built,
                    forced,
                    float(q),
                    at,
                    tolerance=tolerance,
                    max_iterations=max_iterations,
                )
                solved = switch or solved  # the next point continues from ``outer``
            elif at is limit and solved.head is not None:
                rise = known[1:] if known and _at_limit(known[0], limit) else None
                closed = _closed_at_limit(built, outer, forced, limit, solved.head, rise)
                if closed is not None:  # the next point continues from ``outer``
                    solved = _Solved(None, "switch", closed[0], reason=closed[1])
        except SolveDeadlineError as exc:
            # The request's time budget ran out: the remaining points are not computed (a
            # client disconnect, SolveCancelledError, stops the whole request instead).
            skipped = PointReason("not_computed")
            points += [
                SystemCurvePointResult(float(r), None, False, f"not computed: {exc}", skipped)
                for r in flows[i:]
            ]
            break
        if outer.converged:
            previous = outer
        if solved.head is not None:
            points.append(
                SystemCurvePointResult(
                    float(q), solved.head, True, "", npsh_available=npsha(solved)
                )
            )
        else:
            words = forced.words
            message, reason = (
                _message(q, solved, way_through, warm_start, opened, words)
                if not beyond or solved.kind == "switch"
                else _below_message(limit.floor, words)
                if below and limit.floor is not None
                else _beyond_message(limit, words)
            )
            points.append(SystemCurvePointResult(float(q), None, False, message, reason))
    return points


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
    puts them an ulp apart), is one point, at the limit's flow. Empty without a way through."""
    if not has_way_through(built, element):
        return []
    limit = flow_limit(built, element)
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
    grid alone gives (C3).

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
    with search_allowance(num_points):  # status.SearchAllowance
        points = system_curve_points(
            built,
            pump_id,
            flows,
            tolerance=options.tolerance,
            max_iterations=options.max_iterations,
            p_atm=p_atm,
        )
        limit_points = [
            point
            for q in limit_flows(built, pump_id, flows, flow_min, upper)
            for point in system_curve_points(
                built,
                pump_id,
                [q],
                tolerance=options.tolerance,
                max_iterations=options.max_iterations,
                p_atm=p_atm,
            )
        ]
    return SystemCurve(pump_id, points, flow_min, upper, limit_points)
