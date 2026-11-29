"""Two limit points against closed forms, through the public API (docs/proposals/loose-ends.md
§2 SC-3 and SC-4; open-defects-2.md §3 C3, §7; CLAUDE.md D6, D9, D10, D21; METHOD_VERSION
1.6.3).

Written from the proposals, the models (``models/api.py``, ``models/pump_groups.py``) and the
contract by a tester who did not read ``services/``. Every case posts ``POST
/api/v1/system-curve``, ``POST /api/v1/pump-group-curve`` (curve 'system') or ``POST
/api/v1/solve`` through FastAPI's TestClient and checks the response against the closed forms of
``derivations_limit_points`` (the suite's own laws: ``line.Line``, Darcy–Weisbach with Colebrook
and the fluids fitting K; ``element_laws``, the PCHIP pump curve, Crane valve K and the status
rules), never solver code. D6: heads within 0.5 % or 0.01 m, whichever is looser; flows within
0.5 % or Qtol (10⁻⁸ m³/s); a head a message quotes, within D6 of its closed form.

**SC-3** (the contract: a point at the flow limit where every element across the binding cut
passes no flow, and closing it leaves nothing fixing the pressure between it and the pump, is
undetermined: head null, reason valve_at_switch, openHead the head with that element open at zero
flow, openHeadBound 'lower'; the message names the element, says it passes no flow and quotes
the bound). The standby network (``dl.standby``): PU feeds D1's demand d through an ideal tee
T1, a standby reservoir R0 feeds T1 behind a swing check valve CV1 or an ideal FCV V1. At the
limit q = d the standby element passes nothing, and every H ≥ H_open(d) = H_R0 − H_R1 + h_L1(d)
+ h_L2(d) holds. Checked: the limit point between two grid flows (``limitPoints``), and a grid
point exactly at d (the switch itself, no limit point); the grid around them as before (the
closed form below d, beyond_limit above it, V1's below_floor below its floor and its floor's
'upper' switch, all the 1.6.2 rules); and the case's own solve on the vertical. The negative case
(``dl.held``): a reservoir R3, or an ideal reference node N3, on the demand line holds CV1's far
side, so there is no flow limit, no limit point, and the grid point at d keeps its one head,
H_3 − H_R1 + h_L1(d) + h_L2(d) + h_L3a(d), with CV1 closed at zero flow.

**SC-3 at a setting, and the bounded segment** (loose-ends.md §2, As built (A1, 2026-11-28,
METHOD_VERSION 1.6.3): the cases the first build missed or got wrong). Network B
(``dl.PrvStandby``): an ideal PRV V1 in CV1's place, active at its setting passing no flow at q =
d, every H ≥ H_set(d) = z_V1 + p_set/(ρg) − H_R1 + h_L1(d) + h_L2(d) holding there; and its own
solve, V1 closed, on that vertical. Network P2 (``dl.SuctionPsv``): an assigned supply S1 feeding
PU's suction, an ideal PSV V1 spilling the rest to R3, every H ≥ H_set(d) = H_R2 − z_V1 −
p_set/(ρg) + h_LS2(d) + h_LS3(d) holding at q = d. Both on the default range's limit point and on
a grid point exactly at d. Network Q1 (``dl.SuppliedStandby``, the bounded negative): an assigned
supply feeding the demand line through a PRV VP, which a rise of T1's side would turn active at
its setting, so only the segment H_open ≤ H ≤ H_top holds at the limit and the point keeps its
single head H_open with no reason.

**SC-4** (the contract: the group system curve gains /system-curve's limit points, returned as
``limitPoints``, each solved alone as /system-curve solves its own). The station network
(``dl.station_project``): two identical pumps between ideal tees, an FCV FC (setpoint q_f, its
open K from ``fluids.fittings.K_globe_valve_Crane``) on the delivery line. With PB on standby
(off) the duty lies below q_f with FC open, so the duty point gives no vertical; the limit point
at q_f is valve_at_switch with openHead H_sys,open(q_f), 'lower', in the station's words. With
both pumps running FC throttles at q_f, and that duty lies on the standby lineup's vertical
(loose-ends §2 SC-4's picture). A grid landing on q_f, or a range without it, has no limit point.
A station of one pump behind an FCV set above its duty gets /system-curve's own limit point.

Measured on 1.6.2 (c0d39d6, ``git archive`` into a scratch copy with these two files): 16 of the
23 tests fail, every one that reads an SC-3 switch point (1.6.2 reports the open-at-zero-flow
head with no reason) or the group's ``limitPoints`` (1.6.2's group response has none). The 7 that
pass there (the held network on both holders, the four ranges without the limit, the
self-check) check what must not change. The 11 tests added for networks B, P2 and Q1, measured on
1.6.2 at da43e96 (the same code as c0d39d6; a clean tree with its own environment, these two
files copied into a scratch copy of its tests): 9 fail, every one that reads a switch point at a
setting (1.6.2 reports the head H_set(d) as the only head, with no reason). The 2 that pass there
(Q1, whose point must keep its single head, and the new closed forms' self-check) check what must
not change. In all, 25 of the 34 tests fail on 1.6.2; on 1.6.3 all 34 pass.
"""

import itertools
import re
from typing import Any

import fluids.fittings
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.api import SystemCurveResponse
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.pump_groups import PumpGroupCurveResponse
from tests.reference import derivations_limit_points as dl
from tests.reference import derivations_pump_groups as dg
from tests.reference import element_laws as el

SYSTEM = "/api/v1/system-curve"
GROUP = "/api/v1/pump-group-curve"
SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
IDENTITY = 1.0e-9
DEFAULT_POINTS = 41
DEFAULT_FLOW_MAX = 1.2 * 0.04 * 1.0
"""m³/s: 1.2 × curve_a's largest flow × PU's speed (the request's documented default)."""
CLEARANCE = 0.01
"""A grid flow checked against a closed form or a regime is kept this fraction of the limit
(or floor) clear of it."""

AT_OR_ABOVE = re.compile(r"at or above (-?\d+(?:\.\d+)?) m(?![\w³²])")
AT_OR_BELOW = re.compile(r"at or below (-?\d+(?:\.\d+)?) m(?![\w³²])")
"""The bound of the heads that hold at a switch, as the undetermined-head messages quote it."""
NO_FLOW = re.compile(r"\b(?:no|zero) flow\b")
"""SC-3's message says the element passes no flow."""
PUMP_WORDS = ("pump's", "suction", "discharge", "across the pump")
"""What a group system curve point's message must not say: the station's inlet, outlet and
rise replace a pump's sides and head (``test_pump_groups.in_station_words``)."""

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.94.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.94.{n // 256 % 256}.{n % 256}", 50000))

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if self._sent == 40:
            self._client, self._sent = self._new(), 0
        self._sent += 1
        response: httpx.Response = self._client.post(path, json=body)
        assert response.status_code == 200, f"{response.status_code} {response.text[:2000]}"
        data: dict[str, Any] = response.json()
        return data

    def curve(self, project: Project, pump_id: str, **flows: float | int) -> dict[str, Any]:
        """POST /system-curve; the response must also validate as the schema's."""
        data = self.post(SYSTEM, {"project": as_json(project), "pumpId": pump_id, **flows})
        SystemCurveResponse.model_validate(data)
        return data

    def group(self, project: Project, **options: Any) -> dict[str, Any]:
        """POST /pump-group-curve for the station of PA and PB, curve 'system'."""
        body = {"project": as_json(project), "pumpIds": ["PA", "PB"], "curve": "system", **options}
        data = self.post(GROUP, body)
        PumpGroupCurveResponse.model_validate(data)
        assert data["converged"] is True, data["message"]
        return data

    def solve(self, project: Project) -> dict[str, Any]:
        body = {"project": as_json(project), "options": {"includeSystemCurve": False}}
        state: dict[str, Any] = self.post(SOLVE, body)["solvedState"]
        assert state["converged"], state["convergence"]["message"]
        return state


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


def as_json(project: Project) -> dict[str, Any]:
    data: dict[str, Any] = project.model_dump(mode="json", by_alias=True, exclude_none=True)
    return data


def flow_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), FLOW_FLOOR)


def head_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), HEAD_FLOOR)


def same(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= IDENTITY * max(1.0, abs(want))


WITH_A_HEAD: dict[str, Any] = {
    "converged": True,
    "reason": None,
    "message": "",
    "componentIds": [],
    "assignedFlowNodeIds": [],
    "limitFlow": None,
    "passedFlow": None,
    "openHead": None,
    "openHeadBound": None,
    "startsTried": [],
}
"""A point with a head carries none of the fields that say why a point has none."""


# --------------------------------------------------------------------------- shared checks


def check_grid(points: list[dict[str, Any]], flow_min: float, flow_max: float, n: int) -> None:
    """``points`` are n evenly spaced flows from flow_min to flow_max, in flow order."""
    assert len(points) == n
    for point, want in zip(points, np.linspace(flow_min, flow_max, n), strict=True):
        assert abs(point["flow"] - want) <= IDENTITY * max(1.0, abs(want)), (point["flow"], want)


def switch_failures(
    point: dict[str, Any],
    *,
    flow: float,
    element_id: str,
    open_head: float,
    bound: str,
    station: bool = False,
    no_flow: bool = False,
) -> list[str]:
    """A point at a switch (a limit point, or the grid point at the limit or floor): its flow
    (D6's flow tolerance), no head, valve_at_switch naming only ``element_id``, openHead
    ``open_head`` (D6), openHeadBound ``bound``, none of the other reasons' data and no NPSHa;
    a message that says the head (the rise, for a station) is undetermined, names the element,
    quotes the bound on its side within D6 of ``open_head`` and never says that no steady state
    carries the flow or that there is no way through. ``no_flow``: it also says the element
    passes no flow (SC-3). ``station``: in the station's words, never a pump's. The fields are
    those a group system curve point shares with /system-curve's, so either model passes."""
    failures = []
    if not flow_ok(point.get("flow"), flow):
        failures.append(f"flow {point.get('flow')!r} vs {flow!r}")
    want = {
        "head": None,
        "converged": False,
        "reason": "valve_at_switch",
        "componentIds": [element_id],
        "openHeadBound": bound,
        "assignedFlowNodeIds": [],
        "limitFlow": None,
        "passedFlow": None,
        "startsTried": [],
    }
    got = {k: point.get(k, "missing") for k in want}
    if got != want:
        failures.append(f"{got}")
    if point.get("npshAvailable") is not None:
        failures.append(f"npshAvailable {point.get('npshAvailable')!r}")
    if not head_ok(point.get("openHead"), open_head):
        failures.append(f"openHead {point.get('openHead')!r} vs the closed form {open_head!r}")
    message = point.get("message", "")
    text = message.lower()
    quoted = [float(v) for v in (AT_OR_ABOVE if bound == "lower" else AT_OR_BELOW).findall(text)]
    if (
        "undetermined" not in text
        or f"'{element_id}'" not in message
        or "no steady state" in text
        or "no way through" in text
        or not quoted
        or not all(head_ok(v, open_head) for v in quoted)
        or (no_flow and NO_FLOW.search(text) is None)
        or (station and any(w in text for w in PUMP_WORDS))
    ):
        failures.append(f"message {message!r}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def beyond_failures(
    point: dict[str, Any], *, element_id: str, limit: float, passed: float, nodes: list[str]
) -> list[str]:
    """A grid point above the flow limit (the 1.6.2 rule, unchanged): no head, beyond_limit
    naming ``element_id`` and the assigned-flow nodes the bound counts, limitFlow ``limit``
    and passedFlow ``passed`` (identities), and a message that says no steady state carries the
    flow and names the element."""
    got = {k: point[k] for k in ("head", "converged", "reason", "componentIds")}
    want = {
        "head": None,
        "converged": False,
        "reason": "beyond_limit",
        "componentIds": [element_id],
    }
    failures = [] if got == want else [f"{got}"]
    if point["assignedFlowNodeIds"] != nodes:
        failures.append(f"assignedFlowNodeIds {point['assignedFlowNodeIds']}")
    if not (same(point["limitFlow"], limit) and same(point["passedFlow"], passed)):
        failures.append(f"limit {point['limitFlow']!r}, passed {point['passedFlow']!r}")
    if point["openHead"] is not None:
        failures.append(f"openHead {point['openHead']!r}")
    message = point["message"]
    text = message.lower()
    if "no steady state" not in text or "undetermined" in text or f"'{element_id}'" not in message:
        failures.append(f"message {message!r}")
    return [f"Q {point['flow']!r}: {f}" for f in failures]


def with_a_head_failures(point: dict[str, Any], want: float) -> list[str]:
    """A grid point with a head: the closed form (D6) and none of the why-fields."""
    failures = []
    if not head_ok(point["head"], want):
        failures.append(f"head {point['head']!r} vs {want!r}")
    got = {k: point[k] for k in WITH_A_HEAD}
    if got != WITH_A_HEAD:
        failures.append(f"{got}")
    return [f"Q {point['flow']!r}: {f}" for f in failures]


# --------------------------------------------------------------------------- SC-3


def standby_grid_failures(points: list[dict[str, Any]], net: dl.Standby) -> list[str]:
    """Each grid point clear of the limit d (and of V1's floor d − q_v): the 1.6.2 rules. Inside
    the window, the closed form with the standby element open (its rule, margin 0: open is the
    only state that supplies D1 there); above d, beyond_limit naming it and D1, limitFlow d and
    passedFlow 0; below V1's floor, below_floor naming V1 and D1, limitFlow d − q_v and
    passedFlow q_v."""
    floor = net.d - net.q_v if net.element == "fcv" else -np.inf
    failures = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.d) >= CLEARANCE * net.d, f"grid flow {q} is too close to the limit"
        if net.element == "fcv":
            assert abs(q - floor) >= CLEARANCE * net.d, f"grid flow {q} is too close to the floor"
        if q > net.d:
            failures += beyond_failures(
                point, element_id=net.element_id, limit=net.d, passed=0.0, nodes=["D1"]
            )
        elif q < floor:
            got = {k: point[k] for k in ("head", "converged", "reason", "componentIds")}
            if got != {
                "head": None,
                "converged": False,
                "reason": "below_floor",
                "componentIds": ["V1"],
            }:
                failures.append(f"Q {q!r}: {got}")
            if not (same(point["limitFlow"], floor) and same(point["passedFlow"], net.q_v)):
                failures.append(f"Q {q!r}: floor {point['limitFlow']!r}, {point['passedFlow']!r}")
            if point["assignedFlowNodeIds"] != ["D1"]:
                failures.append(f"Q {q!r}: assignedFlowNodeIds {point['assignedFlowNodeIds']}")
        else:
            assert dl.standby_open_problem(net, q) is None, (q, dl.standby_open_problem(net, q))
            failures += with_a_head_failures(point, dl.standby_head(net, q))
    return failures


def floor_failures(point: dict[str, Any], net: dl.Standby) -> list[str]:
    """V1's floor, d − q_v, as a limit point (the 1.6.2 rule, unchanged): V1 passes exactly q_v,
    every H ≤ H_sys(d − q_v) holds, 'upper'."""
    return switch_failures(
        point,
        flow=net.d - net.q_v,
        element_id="V1",
        open_head=dl.standby_floor_head(net),
        bound="upper",
    )


def limit_failures(point: dict[str, Any], net: dl.Standby) -> list[str]:
    """SC-3: the point at the limit d, the standby element passing no flow: undetermined from
    H_open(d) up."""
    return switch_failures(
        point,
        flow=net.d,
        element_id=net.element_id,
        open_head=dl.standby_open_head(net),
        bound="lower",
        no_flow=True,
    )


ELEMENTS: list[Any] = [pytest.param("check", id="check valve"), pytest.param("fcv", id="FCV")]


@pytest.mark.parametrize("element", ELEMENTS)
def test_sc3_the_limit_point_where_the_standby_passes_no_flow(
    api: Api, element: dl.StandbyElement
) -> None:
    """The default range (0 to 0.048 m³/s, 41 points, as the web app asks): d = 0.021 m³/s lies
    between the grid flows 0.0204 and 0.0216, so limitPoints holds the point at d, strictly
    between them: undetermined, openHead H_open(d) (closed form, D6), 'lower', the element named,
    its message saying it passes no flow. V1 also sets the floor d − q_v = 0.015 m³/s (between
    0.0144 and 0.0156), whose point comes first, the 1.6.2 'upper' switch. The grid is as on
    1.6.2: the closed form inside the window, beyond_limit above d, below_floor below V1's
    floor."""
    net = dl.standby(element)
    response = api.curve(net.project(), "PU")
    assert response["pumpId"] == "PU"
    assert response["flowRange"]["min"] == 0.0
    assert response["flowRange"]["max"] == pytest.approx(DEFAULT_FLOW_MAX, rel=1.0e-15)
    points = response["points"]
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    assert response["converged"] == [p["converged"] for p in points]
    flows = [p["flow"] for p in points]
    k = int(np.searchsorted(flows, net.d))
    assert flows[k - 1] < net.d < flows[k]
    failures = standby_grid_failures(points, net)
    assert sum(p["head"] is not None for p in points) >= 4
    assert sum(p["flow"] > net.d for p in points) >= 5
    limits = response["limitPoints"]
    assert [p["flow"] for p in limits] == sorted(p["flow"] for p in limits)
    if element == "fcv":
        assert len(limits) == 2, limits
        failures += floor_failures(limits[0], net)
    else:
        assert len(limits) == 1, limits
    at = limits[-1]
    failures += limit_failures(at, net)
    if not flows[k - 1] < at["flow"] < flows[k]:
        failures.append(f"limit point {at['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    assert not failures, "\n".join(failures)


RANGES_ON_THE_LIMIT = [
    pytest.param(0.0, 2.0, 2, id="mid-range"),
    pytest.param(0.5, 1.0, 4, id="the last flow"),
    pytest.param(1.0, 1.25, 0, id="the first flow"),
]


@pytest.mark.parametrize("element", ELEMENTS)
@pytest.mark.parametrize(("low", "high", "at"), RANGES_ON_THE_LIMIT)
def test_sc3_a_grid_point_on_the_limit_is_the_switch(
    api: Api, element: dl.StandbyElement, low: float, high: float, at: int
) -> None:
    """Five points from low × d to high × d whose grid point ``at`` is d exactly (np.linspace's
    flows: low and high scale d by powers of two or are its ends): that grid point is SC-3's
    switch, undetermined from H_open(d) up, so limitPoints holds no point at d; any limit point
    is V1's floor (the 1.6.2 rule: inside the range and at no grid flow). The other grid points
    are as on 1.6.2."""
    net = dl.standby(element)
    d = net.d
    assert np.linspace(low * d, high * d, 5)[at] == d
    response = api.curve(net.project(), "PU", flowMin=low * d, flowMax=high * d, numPoints=5)
    points = response["points"]
    check_grid(points, low * d, high * d, 5)
    assert points[at]["flow"] == d
    failures = limit_failures(points[at], net)
    failures += standby_grid_failures([p for i, p in enumerate(points) if i != at], net)
    for point in response["limitPoints"]:
        assert element == "fcv", response["limitPoints"]
        failures += floor_failures(point, net)
    assert not failures, "\n".join(failures)


RANGES_WITHOUT_THE_LIMIT = [
    pytest.param(0.0, 0.8, id="ends below"),
    pytest.param(1.2, 2.4, id="starts above"),
]


@pytest.mark.parametrize("element", ELEMENTS)
@pytest.mark.parametrize(("low", "high"), RANGES_WITHOUT_THE_LIMIT)
def test_sc3_a_range_without_the_limit_has_no_point_at_it(
    api: Api, element: dl.StandbyElement, low: float, high: float
) -> None:
    """Five points from low × d to high × d: d lies outside the range, so no limit point stands
    at it; any limit point is V1's floor (inside (0, 0.8 d] and at no grid flow there). The
    grid points are as on 1.6.2."""
    net = dl.standby(element)
    d = net.d
    response = api.curve(net.project(), "PU", flowMin=low * d, flowMax=high * d, numPoints=5)
    check_grid(response["points"], low * d, high * d, 5)
    failures = standby_grid_failures(response["points"], net)
    for point in response["limitPoints"]:
        assert element == "fcv", response["limitPoints"]
        assert high < 1.0, response["limitPoints"]
        failures += floor_failures(point, net)
    assert not failures, "\n".join(failures)


def test_sc3_the_solve_sits_on_the_vertical(api: Api) -> None:
    """The case's own solve of the standby network with CV1 (``dl.standby_duty``): CV1 closed at
    zero flow, PU passing d on its curve at H₀(d) (D6). That operating point lies more than 1 m
    above H_open(d) (closed forms, 24.4 m here), so it is one of the heads the limit point's
    range holds: the chart's vertical at d runs through it (loose-ends §2 SC-3). The limit point
    of the default range quotes a bound at or below the solve's head."""
    net = dl.standby("check")
    duty = dl.standby_duty(net)
    state = api.solve(net.project())
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running"
    assert flow_ok(pu["operatingFlow"], duty.flow), pu
    assert head_ok(pu["operatingHead"], duty.head), (pu["operatingHead"], duty.head)
    cv1 = state["valveResults"]["CV1"]
    assert cv1["state"] == "closed", cv1
    assert flow_ok(cv1["flow"], 0.0), cv1
    open_head = dl.standby_open_head(net)
    assert duty.head > open_head + 1.0
    [limit] = api.curve(net.project(), "PU")["limitPoints"]
    assert limit_failures(limit, net) == []
    assert limit["openHead"] <= pu["operatingHead"]


HOLDERS: list[Any] = [
    pytest.param("reservoir", id="a reservoir"),
    pytest.param("reference_node", id="a reference node"),
]


@pytest.mark.parametrize("holder", HOLDERS)
def test_sc3_a_fixed_head_holding_the_far_side_keeps_the_single_head(
    api: Api, holder: dl.Holder
) -> None:
    """The negative case (``dl.held``): R3 (or N3) on D1's line holds CV1's far side, so it
    takes or gives any flow and nothing limits the forced flow: no limit point, on the default
    range or on a grid with d on it. CV1 is closed at every flow sampled (its rule,
    STATE_MARGIN), and every point has the closed form H_3 − H_R1 + h_L1(q) + h_L2(q) +
    h_L3a(q) − h_L6(d − q) (D6), with none of the why-fields; at q = d, CV1 passing no flow,
    that is one head, the point's, not a range."""
    net = dl.held(holder)
    d = net.d
    failures = []
    for grid in ({}, {"flowMin": 0.0, "flowMax": 2.0 * d, "numPoints": 5}):
        response = api.curve(net.project(), "PU", **grid)
        assert response["limitPoints"] == []
        points = response["points"]
        if grid:
            check_grid(points, 0.0, 2.0 * d, 5)
            assert points[2]["flow"] == d
        else:
            check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
        for point in points:
            q = point["flow"]
            problem = dl.held_closed_problem(net, q)
            assert problem is None, (q, problem)
            failures += with_a_head_failures(point, dl.held_head(net, q))
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- SC-3 at a setting

AtLimit = dl.PrvStandby | dl.SuctionPsv | dl.SuppliedStandby

UNDETERMINED_AT_THE_LIMIT = "is undetermined: at this flow, the flow limit, "
"""The marker phrase the published reason description (``SystemCurvePoint.reason``) gives SC-3's
message."""


def at_limit_grid_failures(points: list[dict[str, Any]], net: AtLimit) -> list[str]:
    """Each grid point clear of the limit (``net.limit``): below it, the closed form
    (``net.head``) with every valve in the state its rule selects there (``net.state_problem``);
    above it, beyond_limit naming ``net.element_id`` and the assigned flows ``net.node_ids``,
    limitFlow the limit and passedFlow 0 (the 1.6.2 rule, unchanged)."""
    failures = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.limit) >= CLEARANCE * net.limit, f"grid flow {q} is too close"
        if q > net.limit:
            failures += beyond_failures(
                point,
                element_id=net.element_id,
                limit=net.limit,
                passed=0.0,
                nodes=list(net.node_ids),
            )
            continue
        problem = net.state_problem(q)
        assert problem is None, (q, problem)
        failures += with_a_head_failures(point, net.head(q))
    return failures


def setting_failures(point: dict[str, Any], net: dl.PrvStandby | dl.SuctionPsv) -> list[str]:
    """SC-3 at a setting: the point at the limit d, V1 active at its setting passing no flow:
    undetermined from H_set(d) up ('lower', V1 named, no NPSHa), its message in the published
    marker phrase, saying V1 passes no flow at its setting."""
    failures = switch_failures(
        point,
        flow=net.limit,
        element_id=net.element_id,
        open_head=net.open_head(),
        bound="lower",
        no_flow=True,
    )
    message = point.get("message", "")
    if UNDETERMINED_AT_THE_LIMIT not in message or "at its setting" not in message.lower():
        failures.append(f"Q {point.get('flow')!r}: message {message!r}")
    return failures


SETTINGS: list[Any] = [
    pytest.param(dl.PrvStandby(), id="PRV standby"),
    pytest.param(dl.SuctionPsv(), id="suction PSV"),
]


@pytest.mark.parametrize("net", SETTINGS)
def test_sc3_a_valve_at_its_setting_passing_no_flow_gives_the_vertical(
    api: Api, net: dl.PrvStandby | dl.SuctionPsv
) -> None:
    """The setting case the first build missed (loose-ends.md §2, As built (A1, 2026-11-28,
    METHOD_VERSION 1.6.3): "a PRV or PSV active at its setting"). Network B
    (``dl.PrvStandby``): an ideal PRV V1 at p_set = 10⁵ Pa (gauge) in CV1's place, R0 at 20 m.
    At q = d it passes nothing, active, holding T1 at its setting head h_set(0) = z_V1 +
    p_set/(ρg) (the setpoint is the static gauge pressure at its outlet port, CLAUDE.md D4: no
    atmospheric term; no velocity head at zero flow), L5 carrying nothing, T1 ideal; closed, it
    holds any higher T1. So every H ≥ H_set(d) = z_V1 + p_set/(ρg) − H_R1 + h_L1(d) + h_L2(d)
    holds. Network P2 (``dl.SuctionPsv``): S1 supplies d into TS, PU draws q from TS to R2 (30
    m), an ideal PSV V1 at p_set = 1.5·10⁵ Pa spills d − q to R3 (10 m); at q = d it holds TS at
    h_set(0) = z_V1 + p_set/(ρg), closed any lower, so every H ≥ H_set(d) = H_R2 − z_V1 −
    p_set/(ρg) + h_LS2(d) + h_LS3(d) holds. On the default range (0 to 0.048 m³/s, 41 points) d
    = 0.021 m³/s lies between 0.0204 and 0.0216: limitPoints holds exactly that point,
    valve_at_switch, V1 named, openHead H_set(d) (closed form, D6), 'lower', no NPSHa, its
    message saying V1 is at its setting, passing no flow. The grid is as on 1.6.2: below d, V1
    active at h_set(d − q) (its rule asserted) and the closed form; above d, beyond_limit naming
    V1 and the assigned flow."""
    response = api.curve(net.project(), "PU")
    points = response["points"]
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    k = int(np.searchsorted(flows, net.limit))
    assert flows[k - 1] < net.limit < flows[k]
    assert sum(p["head"] is not None for p in points) >= 4
    assert sum(p["flow"] > net.limit for p in points) >= 5
    failures = at_limit_grid_failures(points, net)
    [at] = response["limitPoints"]
    failures += setting_failures(at, net)
    if not flows[k - 1] < at["flow"] < flows[k]:
        failures.append(f"limit point {at['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("net", SETTINGS)
@pytest.mark.parametrize(("low", "high", "at"), RANGES_ON_THE_LIMIT)
def test_sc3_a_grid_point_on_a_setting_limit_is_the_switch(
    api: Api, net: dl.PrvStandby | dl.SuctionPsv, low: float, high: float, at: int
) -> None:
    """Five points from low × d to high × d whose grid point ``at`` is d exactly (as in
    ``test_sc3_a_grid_point_on_the_limit_is_the_switch``): that grid point gives the same
    vertical as the limit point, undetermined from H_set(d) up, V1 at its setting passing no
    flow (As built, A1: "at the limit point and at an evenly spaced flow at the limit"), so
    limitPoints is empty (neither network has a floor). The other grid points are as on
    1.6.2."""
    d = net.limit
    assert np.linspace(low * d, high * d, 5)[at] == d
    response = api.curve(net.project(), "PU", flowMin=low * d, flowMax=high * d, numPoints=5)
    points = response["points"]
    check_grid(points, low * d, high * d, 5)
    assert points[at]["flow"] == d
    failures = setting_failures(points[at], net)
    failures += at_limit_grid_failures([p for i, p in enumerate(points) if i != at], net)
    assert response["limitPoints"] == []
    assert not failures, "\n".join(failures)


def test_sc3_the_solve_sits_on_the_prv_vertical(api: Api) -> None:
    """Network B's own solve (``dl.PrvStandby.duty``): PU passing d alone at H₀(d) puts EGL(T1)
    = H_R1 − h_L1(d) + H₀(d) − h_L2(d) far above h_set(0), so prvstatus keeps V1 closed at zero
    flow, and PU runs at (d, H₀(d)) (D6). That operating point lies more than 1 m above H_set(d)
    (closed forms, 31.2 m here), on the vertical the limit point draws: its openHead lies at or
    below the solve's head (loose-ends §2 SC-3's picture, at a setting)."""
    net = dl.PrvStandby()
    duty = net.duty()
    state = api.solve(net.project())
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running"
    assert flow_ok(pu["operatingFlow"], duty.flow), pu
    assert head_ok(pu["operatingHead"], duty.head), (pu["operatingHead"], duty.head)
    v1 = state["valveResults"]["V1"]
    assert v1["state"] == "closed", v1
    assert flow_ok(v1["flow"], 0.0), v1
    assert duty.head > net.open_head() + 1.0
    [limit] = api.curve(net.project(), "PU")["limitPoints"]
    assert setting_failures(limit, net) == []
    assert limit["openHead"] <= pu["operatingHead"]


def test_sc3_a_part_whose_rise_would_move_a_valve_keeps_the_single_head(api: Api) -> None:
    """The bounded negative (network Q1, ``dl.SuppliedStandby``; As built, A1: "a PRV passing an
    assigned supply into the discharge's part turns active at its setting, so only a segment of
    heads holds, which a one-sided bound cannot say"). The standby network with CV1, D1's line
    split by an ideal tee T2, and an assigned supply S3 (s) feeding T2 through an ideal PRV VP
    at p_VP. CV1 passes d − s − q, so the flow limit is q_L = d − s, where CV1 passes nothing.
    Closing CV1 leaves T1's side with nothing fixing it but VP, and the heads across PU that hold
    at q_L are the segment

        H_open = H_R0 − H_R1 + h_L1(q_L) + h_L2(q_L)
        H_top  = h_set,VP(s) − h_L8(s) + h_L3a(q_L) − H_R1 + h_L1(q_L) + h_L2(q_L)

    with h_set,VP(s) = z_VP + p_VP/(ρg) + v_L8(s)²/(2g). At H_open, CV1 is open at zero flow
    (EGL(T1) = H_R0) and VP open below its setting; raising EGL(T1) above H_R0 (CV1 closed,
    its rule holding there) raises VP's outlet, EGL(T1) − h_L3a(q_L) + h_L8(s), until it reaches
    h_set,VP(s) and VP turns active. VP must still pass s (S3's only way out), and no PRV state
    passes flow with its outlet above its setting, so no head above H_top holds (15.93 m to
    19.82 m here, closed forms). A 'lower' bound from H_open would claim every head above
    H_top too, so the point keeps its single head H_open, the solve's with CV1 open at zero flow,
    with no reason and none of the why-fields, on the default range's limit point and on a grid
    point exactly at q_L (no limit point then). The grid is the closed form below q_L (CV1 and
    VP open by their rules) and beyond_limit above it, naming CV1 with D1 and S3, limitFlow q_L,
    passedFlow 0."""
    net = dl.SuppliedStandby()
    q_l = net.limit
    assert net.top_head() > net.open_head() + 1.0
    assert net.state_problem(q_l) is None
    response = api.curve(net.project(), "PU")
    points = response["points"]
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    k = int(np.searchsorted(flows, q_l))
    assert flows[k - 1] < q_l < flows[k]
    failures = at_limit_grid_failures(points, net)
    [limit] = response["limitPoints"]
    if not flow_ok(limit["flow"], q_l):
        failures.append(f"limit point flow {limit['flow']!r} vs {q_l!r}")
    failures += with_a_head_failures(limit, net.open_head())
    on = api.curve(net.project(), "PU", flowMin=0.0, flowMax=2.0 * q_l, numPoints=5)
    assert on["limitPoints"] == []
    check_grid(on["points"], 0.0, 2.0 * q_l, 5)
    assert on["points"][2]["flow"] == q_l
    failures += with_a_head_failures(on["points"][2], net.open_head())
    failures += at_limit_grid_failures([p for i, p in enumerate(on["points"]) if i != 2], net)
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- SC-4


def station_grid_failures(points: list[dict[str, Any]], q_f: float) -> list[str]:
    """Each group system curve point clear of q_f (the duty's point among them, where it is
    not at q_f): below q_f the open-valve closed form H_sys,open(Q) (D6; exactly the static
    rise 19 m at Q = 0) with FC open by its rule, none of the why-fields; above it beyond_limit
    naming FC, limitFlow = passedFlow = q_f, in the station's words. Points at q_f are left to
    the caller."""
    failures = []
    for point in points:
        q = point["flow"]
        if same(q, q_f):
            continue
        assert abs(q - q_f) >= CLEARANCE * q_f, f"flow {q} is too close to the setpoint {q_f}"
        if q < q_f:
            if q > 0.0:
                problem = dl.station_open_problem(q, q_f)
                assert problem is None, (q, problem)
            failures += with_a_head_failures(point, dl.station_open_rise(q))
            if q == 0.0 and not same(point["head"], dl.STATION_H_R2 - dl.STATION_H_R1):
                failures.append(f"Q 0: rise {point['head']!r} vs the static rise")
            continue
        failures += beyond_failures(point, element_id="FC", limit=q_f, passed=q_f, nodes=[])
        if any(w in point["message"].lower() for w in PUMP_WORDS):
            failures.append(f"Q {q!r}: message in a pump's words: {point['message']!r}")
    return failures


def station_switch_failures(point: dict[str, Any], q_f: float) -> list[str]:
    """The group system curve's point at FC's setpoint (a limit point, the duty's point or a
    grid point there): undetermined from H_sys,open(q_f) up, FC named, in the station's
    words."""
    return switch_failures(
        point,
        flow=q_f,
        element_id="FC",
        open_head=dl.station_open_rise(q_f),
        bound="lower",
        station=True,
    )


def station_limit_failures(point: dict[str, Any], q_f: float) -> list[str]:
    """SC-4: a limit point of the group system curve, at FC's setpoint: the switch, and not
    marked as the duty's point (where its model has the field)."""
    failures = station_switch_failures(point, q_f)
    if point.get("isDuty", False) is not False:
        failures.append(f"Q {point.get('flow')!r}: a limit point marked isDuty")
    return failures


def station_grid(response: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """The group system curve's grid points (the added duty point left out): n evenly spaced
    flows over flowRange, in flow order."""
    flow_range = response["flowRange"]
    low, high = flow_range["min"], flow_range["max"]
    points = response["systemPoints"]
    assert [p["flow"] for p in points] == sorted(p["flow"] for p in points)
    grid = np.linspace(low, high, n)
    on_grid = [p for p in points if not (p["isDuty"] and not any(g == p["flow"] for g in grid))]
    check_grid(on_grid, low, high, n)
    return on_grid


def test_sc4_the_standby_lineup_gets_its_limit_point(api: Api) -> None:
    """PB on standby (off): the duty (``dl.station_duty``) is PA alone at Q_1 = 0.0405 m³/s,
    below q_f = 0.045 m³/s, FC open; its point has the closed form H_sys,open(Q_1). On the
    default range (0 to 1.2 × the largest of the duty's and the group curve's flows, 41 points)
    q_f lies inside and between two grid flows (asserted), so limitPoints holds exactly one
    point, at q_f, strictly between them: valve_at_switch naming FC, openHead H_sys,open(q_f) =
    H_R2 − H_R1 + h_L1 + h_L2a + K_FC q_f²/(2gA²) + h_L2 (closed form, D6; K_FC from
    ``fluids.fittings.K_globe_valve_Crane``), 'lower', in the station's words. The grid and the
    duty's point are as on 1.6.2."""
    q_f = dl.STATION_SETPOINT
    duty = dl.station_duty("standby")
    response = api.group(dl.station_project("standby"))
    station = response["station"]
    assert station["inlet"] == {"componentId": "T1", "portId": "run_inlet"}
    assert station["outlet"] == {"componentId": "T2", "portId": "run_outlet"}
    assert flow_ok(response["duty"]["flow"], duty.flow), response["duty"]
    assert head_ok(response["duty"]["head"], duty.rise), response["duty"]
    grid = station_grid(response, DEFAULT_POINTS)
    flows = [p["flow"] for p in grid]
    k = int(np.searchsorted(flows, q_f))
    assert 0 < k < len(flows), (flows[0], flows[-1])
    assert flows[k - 1] < q_f < flows[k]
    [at_duty] = [p for p in response["systemPoints"] if p["isDuty"]]
    assert same(at_duty["flow"], response["duty"]["flow"])
    failures = station_grid_failures(response["systemPoints"], q_f)
    assert sum(p["flow"] < q_f for p in grid) >= 5
    assert sum(p["flow"] > q_f for p in grid) >= 5
    [limit] = response["limitPoints"]
    failures += station_limit_failures(limit, q_f)
    if not flows[k - 1] < limit["flow"] < flows[k]:
        failures.append(f"limit point {limit['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    assert not failures, "\n".join(failures)


def test_sc4_the_other_lineups_duty_is_on_the_standby_lineups_vertical(api: Api) -> None:
    """Both pumps running: unthrottled they would pass more than q_f, so FC throttles and the
    duty is (q_f, ΔH_2), ΔH_2 = H₀(q_f/2) − h_LA1(q_f/2) − h_LA2(q_f/2) (``dl.station_duty``,
    each pump on its curve at half the flow, FC active). Its point is FC's switch (the 1.6.2
    rule): valve_at_switch, openHead H_sys,open(q_f), 'lower'. ΔH_2 lies more than 1 m above
    H_sys,open(q_f) (closed forms, 14.1 m here), so the standby lineup's curve, vertical at q_f
    from its limit point's openHead up, passes through this duty (loose-ends §2 SC-4): its
    limit point's openHead lies at or below this duty's rise. Whether this lineup also lists a
    limit point at its own duty's flow the contract leaves open; any it lists is the switch."""
    q_f = dl.STATION_SETPOINT
    duty = dl.station_duty("both")
    open_rise = dl.station_open_rise(q_f)
    assert duty.rise > open_rise + 1.0
    response = api.group(dl.station_project("both"))
    assert same(response["duty"]["flow"], q_f), response["duty"]
    assert head_ok(response["duty"]["head"], duty.rise), (response["duty"]["head"], duty.rise)
    [at] = [p for p in response["systemPoints"] if p["isDuty"]]
    failures = station_switch_failures(at, q_f)
    failures += station_grid_failures(response["systemPoints"], q_f)
    for point in response["limitPoints"]:
        failures += station_limit_failures(point, q_f)
    [standby_limit] = api.group(dl.station_project("standby"))["limitPoints"]
    failures += station_limit_failures(standby_limit, q_f)
    assert not failures, "\n".join(failures)
    assert standby_limit["openHead"] <= response["duty"]["head"]


RANGES_ON_THE_SETPOINT = [
    pytest.param(0.0, 2.0, 2, id="mid-range"),
    pytest.param(0.5, 1.0, 4, id="the last flow"),
]


@pytest.mark.parametrize(("low", "high", "at"), RANGES_ON_THE_SETPOINT)
def test_sc4_a_grid_on_the_setpoint_has_no_limit_point(
    api: Api, low: float, high: float, at: int
) -> None:
    """The standby lineup on five flows from low × q_f to high × q_f whose grid point ``at`` is
    q_f exactly: that grid point is FC's switch (the 1.6.2 rule), so limitPoints is empty; the
    other points (the duty's among them) are the closed form below q_f and beyond_limit above."""
    q_f = dl.STATION_SETPOINT
    assert np.linspace(low * q_f, high * q_f, 5)[at] == q_f
    response = api.group(
        dl.station_project("standby"), flowMin=low * q_f, flowMax=high * q_f, numPoints=5
    )
    grid = station_grid(response, 5)
    assert grid[at]["flow"] == q_f
    failures = station_switch_failures(grid[at], q_f)
    failures += station_grid_failures(response["systemPoints"], q_f)
    assert response["limitPoints"] == []
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(("low", "high"), RANGES_WITHOUT_THE_LIMIT)
def test_sc4_a_range_without_the_setpoint_has_no_limit_point(
    api: Api, low: float, high: float
) -> None:
    """The standby lineup on five flows from low × q_f to high × q_f: q_f lies outside the
    range, so limitPoints is empty; every point is the closed form (a range ending below q_f)
    or beyond_limit (one starting above)."""
    q_f = dl.STATION_SETPOINT
    response = api.group(
        dl.station_project("standby"), flowMin=low * q_f, flowMax=high * q_f, numPoints=5
    )
    station_grid(response, 5)
    failures = station_grid_failures(response["systemPoints"], q_f)
    assert response["limitPoints"] == []
    assert not failures, "\n".join(failures)


POINT_FIELDS = (
    "flow",
    "head",
    "converged",
    "reason",
    "componentIds",
    "assignedFlowNodeIds",
    "limitFlow",
    "passedFlow",
    "openHead",
    "openHeadBound",
    "startsTried",
)
"""The fields a group system curve point shares with /system-curve's, the message aside (in the
station's words) (``test_pump_groups.POINT_FIELDS``)."""


def test_sc4_a_station_of_one_pump_gets_the_system_curves_limit_point(api: Api) -> None:
    """A station of one pump behind an FCV set above its unthrottled flow
    (``dl.one_pump_open_duty``: ``derivations_pump_groups.fcv_line`` with FCV1 at 0.0366 m³/s,
    PU1's duty Q_u = 0.0304 m³/s, FCV1 open). On the default range's grid, sent explicitly to
    both endpoints: the duty's point is no switch (FCV1 open: the closed form H_sys,open(Q_u),
    D6), and q_f lies between two grid flows. /system-curve gives its limit point at q_f (the
    1.6.2 rule, C3); the group system curve of the station of PU1 gives the same point, solved
    as /system-curve solves it: every shared field equal to 10⁻⁹ (PGS5's identity for the grid,
    extended to the limit points), its message in the station's words; both are
    valve_at_switch naming FCV1 with openHead H_sys,open(q_f) = H_R2 − H_R1 + Σ h_line(q_f)
    (closed form, D6), 'lower'."""
    q_f = dl.ONE_PUMP_SETPOINT
    chain, q_u = dl.one_pump_open_duty()
    open_rise = dg.fcv_line_open_rise(chain, q_f)
    project = dg.fcv_line_project(q_f)
    grid = dg.FCV_LINE_GRID
    flows = np.linspace(0.0, dg.FCV_LINE_FLOW_MAX, dg.FCV_LINE_POINTS)
    k = int(np.searchsorted(flows, q_f))
    assert flows[k - 1] < q_f < flows[k]
    assert min(abs(flows - q_f)) >= CLEARANCE * q_f
    single = api.curve(project, "PU1", **grid)
    [single_limit] = single["limitPoints"]
    failures = switch_failures(
        single_limit, flow=q_f, element_id="FCV1", open_head=open_rise, bound="lower"
    )
    body = {"project": as_json(project), "pumpIds": ["PU1"], "curve": "system", **grid}
    response = api.post(GROUP, body)
    PumpGroupCurveResponse.model_validate(response)
    assert response["station"]["inlet"] == {"componentId": "PU1", "portId": "suction"}
    assert response["station"]["outlet"] == {"componentId": "PU1", "portId": "discharge"}
    assert flow_ok(response["duty"]["flow"], q_u), response["duty"]
    [at_duty] = [p for p in response["systemPoints"] if p["isDuty"]]
    failures += with_a_head_failures(at_duty, dg.fcv_line_open_rise(chain, at_duty["flow"]))
    [limit] = response["limitPoints"]
    failures += switch_failures(
        limit, flow=q_f, element_id="FCV1", open_head=open_rise, bound="lower", station=True
    )
    if limit.get("isDuty", False) is not False:
        failures.append("the limit point is marked isDuty")
    differ = [
        (key, limit[key], single_limit[key])
        for key in POINT_FIELDS
        if not (
            same(limit[key], single_limit[key])
            if isinstance(single_limit[key], float)
            else limit[key] == single_limit[key]
        )
    ]
    if differ:
        failures.append(f"group vs /system-curve: {differ}")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- self-checks


def test_the_closed_forms_end_at_their_switches() -> None:
    """The derivations' own consistency (no API): each curve's closed form tends to its
    switch's openHead as the flow tends to the limit from below (the standby branch's losses
    vanish with its flow; FC's open loss is continuous), so the vertical stands on the curve's
    end, within 10⁻⁶ m at d(1 − 10⁻⁹), far inside D6; and FC's K is the cited Crane value, a
    real loss (an ideal FCV's would be 0)."""
    elements: tuple[dl.StandbyElement, ...] = ("check", "fcv")
    for element in elements:
        net = dl.standby(element)
        near = dl.standby_head(net, net.d * (1.0 - 1.0e-9))
        assert abs(near - dl.standby_open_head(net)) < 1.0e-6, element
    q_f = dl.STATION_SETPOINT
    assert abs(dl.station_open_rise(q_f * (1.0 - 1.0e-9)) - dl.station_open_rise(q_f)) < 1.0e-6
    fc = dl.station_fcv()
    assert fc.resistance is not None
    assert fc.resistance.kind == "K"
    assert fc.resistance.value == float(
        fluids.fittings.K_globe_valve_Crane(D1=dl.STATION_LEAD.d, D2=dl.STATION_LEAD.d)
    )
    assert fc.resistance.value > 1.0


def test_the_setting_closed_forms_end_at_their_switches() -> None:
    """The new derivations' own consistency (no API): networks B and P2 tend to H_set(d) and
    network Q1 to H_open(q_L) as q tends to the limit from below (within 10⁻⁶ m at
    limit·(1 − 10⁻⁹): the branch's flow, velocity head and losses vanish), so the vertical (or,
    for Q1, the single head) stands on the curve's end; each setting head at zero flow is z +
    p_set/(ρg) written out (the setpoint is gauge static pressure at the port, CLAUDE.md D4); and
    Q1's segment is real, its top more than 1 m above its foot, with VP open at the foot."""
    networks: tuple[AtLimit, ...] = (dl.PrvStandby(), dl.SuctionPsv(), dl.SuppliedStandby())
    for net in networks:
        near = net.head(net.limit * (1.0 - 1.0e-9))
        assert abs(near - net.open_head()) < 1.0e-6, type(net).__name__
    for setting in (dl.PrvStandby(), dl.SuctionPsv()):
        valve = setting.valve()
        assert setting.setting_head(0.0) == valve.elevation + valve.setpoint / (dl.RHO * dl.dv.G)
    q_net = dl.SuppliedStandby()
    assert q_net.top_head() - q_net.open_head() > 1.0
    assert q_net.state_problem(q_net.limit) is None
