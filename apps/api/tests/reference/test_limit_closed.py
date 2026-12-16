"""Limit points of slice B-closed against closed forms, through the public API
(docs/proposals/solver-limits.md §6.3, B2-1: "At the limit, where the cut's elements stay closed
from every start, the point is `not_converged` … report 'lower' (G2b, …) or 'both' (E, J, J2,
…)"; CLAUDE.md D6, D9, D10).

Written from the proposal, D10, D9, TSD §5.6, the models (``models/api.py``) and the existing
reference tests by a tester who did not read ``services/``. Every case posts ``POST
/api/v1/system-curve`` or ``POST /api/v1/solve`` through FastAPI's TestClient and checks the
response's fields against the closed forms of ``derivations_limit_closed`` (the suite's own laws,
never solver code). D6: heads within 0.5 % or 0.01 m, whichever is looser; flows within 0.5 % or
Qtol (10⁻⁸ m³/s); a flow limit that is an assigned flow or a difference of two is checked to 10⁻⁹
relative (``same``): the bound is exact, not found by a search.

In each network the pump PU (in network 5 a station of two) feeds a demand D1 beside a tank R0
behind a valve V1, the cut at the flow limit, which the status rules close in every state that
holds there, so no solve of the point converges from any start (on the slice's base every such
point below is ``not_converged`` in every listing, but network 3's, which converges with V1 at
zero flow in some listings and on some kernels, as the proposal's J2 did). What holds there:

**1. The foot set by a PSV** (``dc.PsvFoot``, network G2b's shape): D1 is fed through a PSV VP set
above R0's head, so at the limit q = d VP's inlet at its setting bounds the heads below and V1 is
closed at every head that holds: every head H ≥ H_foot = h_set,VP(d) + h_L3(d) + h_L2(d) + h_L1(d)
− H_R1 = 18.8967 m holds and none below (the head across the pump at which VP, which closes below
it, reaches its switch). The limit point is valve_at_switch, openHeadBound 'lower', openHead
H_foot (D6), naming the cut (V1, the element the beyond_limit points name), in all eight listings
of ``dc.LISTINGS``, and so is a grid point exactly at d. Below d no steady state exists (V1
passing forward flow would put T1 below the PSV's setting), above d beyond_limit. Pinned by
/solve with PU on a straight curve through (d, H_t): at H_foot + 0.25 m (past D6's 0.094 m),
+ 10 m and + 100 m PU runs at (d, H_t), VP open, V1 closed; at H_foot − 0.25 m, − 1 m and − 5 m
no steady state exists and the solve does not converge. The network's own solve runs at (d,
41.98 m), on the vertical.

**2. Any head, at a limit with no floor** (``dc.AnyHeadPsv``, network E's shape): V1 is a PSV set
16.65 m above R0's head, so it passes no forward flow, and at q = d its rules keep it closed at
every head across PU: 'both', naming V1, in all eight listings, its openHead not asserted (no
bound: "the head of the state that shows any head holding", the published description), only
that the words quote it. Pinned by /solve at three heads (T1 below R0, between R0 and V1's
setting, above the setting): each holds at d.

**3. Any head, at a floor equal to the limit** (``dc.AnyHeadFcv0``, networks J and J2's shape): V1
an FCV of setpoint 0, so the floor equals the limit d; at d V1 is closed under a reverse head and
active at zero flow under a forward one: 'both', naming V1, in all eight listings with one answer
(the proposal: "B-closed must give 'both' for J2 in every order"), the grid below_floor and
beyond_limit around it. Pinned by /solve with T1 5 m below and 20 m above R0: each holds at d.

**4. The refusal: a segment, the cut closed** (``dc.SegmentClosedCut``): network 1 with a supply S3
entering the freed part through a PRV VR. At q_L = d − s the heads that hold are the segment
H_low = 20.289 m ≤ H ≤ H_high = 49.249 m (VP at its setting below, VR at its setting above), the
cut closed at every one: no vertical is true, so the point claims none and keeps
``not_converged`` (CLAUDE.md D10: "a claim must be shown"), as a limit point in all eight
listings and as a grid point exactly at q_L. Pinned by /solve: 1 m inside each end PU runs at
(q_L, H_t); 1 m outside each end no steady state exists. The network's own solve runs inside it.

**5. A station's duty point** (``dc.StationFoot``, the review of the prototype's BC-R9): network 1
with two identical pumps in parallel in PU's place, between S = TS:run_inlet and D =
TD:run_outlet. The case's duty is the station passing d, each member d/2, at the rise H_a(d/2) −
h_LA1(d/2) − h_LA2(d/2) = 44.114 m; d is the limit, so the group system curve's duty point (POST
/api/v1/pump-group-curve, curve 'system') is valve_at_switch, 'lower', from network 1's foot (the
rise in place of the head), naming V1, no limit point beside it, the system duty check agreeing.

Measured on the slice's base (``de2df0f``: a copy of its ``apps/api/{src,tests}`` with these two
files on ``PYTHONPATH``), on both OpenBLAS kernels (OPENBLAS_CORETYPE unset, SkylakeX here, and
Haswell) with the same verdicts: 29 of the 56 tests fail there, each on the point at the limit.
Networks 1 and 2: every listing's limit point (and network 1's grid point at d) is
``not_converged`` ("the flows that controls 'PU' and assigned-flow node(s) 'D1' fix meet in a part
of the network that no reservoir or reference node reaches …"); network 3: ``not_converged`` in 5
of the 8 listings and the head 12.0287 m (T1 at R0's level, V1 open at zero flow, no reason) in
the other 3 with the default kernel, 4 and 4 with Haswell's, so its one-answer test fails too;
network 5: the duty point ``not_converged`` and the system duty check disagreeing ("… has no
rise …"). Every grid point there is as derived (no head below the limit, beyond_limit or
below_floor around it, exactly). The 27 that pass there are the pins and the own solves (through
/solve, which the slice does not change), network 4's refusals (a guard: the base already keeps
``not_converged`` there) and the closed forms' self-check. On the slice's working tree as built
(uncommitted, 2026-12-16), all 56 pass on both kernels, the feet within 10⁻¹² m of the closed
form.
"""

import itertools
import math
import re
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.api import SystemCurveResponse
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.pump_groups import PumpGroupCurveResponse
from tests.reference import derivations as dv
from tests.reference import derivations_limit_closed as dc
from tests.reference import derivations_limit_verticals as dl
from tests.reference import element_laws as el
from tests.reference.derivations_limit_bounds import exact_sum
from tests.reference.derivations_pumps import curve_a

SYSTEM = "/api/v1/system-curve"
SOLVE = "/api/v1/solve"
GROUP = "/api/v1/pump-group-curve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
IDENTITY = 1.0e-9
DEFAULT_POINTS = 41
DEFAULT_FLOW_MAX = 1.2 * curve_a().points[-1].flow
"""m³/s: 1.2 × curve_a's largest flow × PU's speed 1 (the request's documented default)."""
CLEARANCE = 0.01
"""A grid flow checked against a closed form is kept this fraction of the limit clear of it."""

AT_OR_ABOVE = re.compile(r"at or above (-?\d+(?:\.\d+)?(?:e[-+]?\d+)?) m(?![\w³²])")
"""The bound of the heads that hold, as the undetermined-head messages quote it."""
NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?")
NO_FLOW = re.compile(r"\b(?:no|zero) flow\b")
THEM = re.compile(r"\bthem\b")
AT_THE_LIMIT = "is undetermined: at this flow, the flow limit, "
"""The marker phrase of a vertical at the flow limit (the published reason description); a
'both' at a limit with no floor keeps it (proposal §6.3's design: "at this flow, the flow limit,
any head across the pump holds")."""
AT_BOTH = "is undetermined: at this flow, both the flow limit and its floor, "
"""The marker phrase of 'both' at a floor equal to the limit (the published reason
description)."""
ANY_HEAD = "any head"
NO_STEADY_STATE = ("not_converged", "no_steady_state_found")
"""The reasons a grid point may give where, by the derivations, no steady state carries its flow
but the bounds (which do not see a PSV's setting) do not say so: its solve found none from its
starts, or did not converge."""

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.88.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``). /system-curve answers
    are kept per request body, so that a test reading every listing's answer posts each once."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0
        self._curves: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.88.{n // 256 % 256}.{n % 256}", 50000))

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if self._sent == 40:
            self._client, self._sent = self._new(), 0
        self._sent += 1
        response: httpx.Response = self._client.post(path, json=body)
        assert response.status_code == 200, f"{response.status_code} {response.text[:2000]}"
        data: dict[str, Any] = response.json()
        return data

    def curve(self, project: Project, **flows: float | int) -> dict[str, Any]:
        """POST /system-curve for PU; the response must also validate as the schema's."""
        body = {"project": as_json(project), "pumpId": "PU", **flows}
        key = repr(body)
        if key not in self._curves:
            data = self.post(SYSTEM, body)
            SystemCurveResponse.model_validate(data)
            self._curves[key] = data
        return self._curves[key]

    def solve(self, project: Project) -> dict[str, Any]:
        """POST /solve; the solved state, converged or not."""
        body = {"project": as_json(project), "options": {"includeSystemCurve": False}}
        state: dict[str, Any] = self.post(SOLVE, body)["solvedState"]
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


LISTINGS: list[Any] = [pytest.param(listing, id=listing) for listing in dc.LISTINGS]
ORDERS: list[Any] = [pytest.param(listing, id=listing) for listing in dc.LISTINGS[:2]]


# --------------------------------------------------------------------------- shared checks


def check_grid(points: list[dict[str, Any]], flow_min: float, flow_max: float, n: int) -> None:
    """``points`` are n evenly spaced flows from flow_min to flow_max, in flow order."""
    assert len(points) == n
    for point, want in zip(points, np.linspace(flow_min, flow_max, n), strict=True):
        assert abs(point["flow"] - want) <= IDENTITY * max(1.0, abs(want)), (point["flow"], want)


def between(flows: list[float], q: float) -> int:
    """The index k of the first grid flow above q, with flows[k − 1] < q < flows[k]."""
    k = int(np.searchsorted(flows, q))
    assert 0 < k < len(flows), (q, flows)
    assert flows[k - 1] < q < flows[k], (q, flows)
    return k


def no_steady_state_failures(point: dict[str, Any]) -> list[str]:
    """A grid point below the limit where no steady state carries the flow (derivations) and no
    bound says so: no head, and a reason that does not claim one ("its solve found no steady
    state" or "did not converge"), never a vertical."""
    got = {k: point.get(k, "missing") for k in ("head", "converged", "openHeadBound")}
    if got != {"head": None, "converged": False, "openHeadBound": None}:
        return [f"Q {point['flow']!r}: {got}"]
    if point["reason"] not in NO_STEADY_STATE:
        return [f"Q {point['flow']!r}: reason {point['reason']!r}"]
    return []


def bound_failures(
    point: dict[str, Any],
    *,
    reason: str,
    cut: tuple[str, ...],
    nodes: tuple[str, ...],
    bound: float,
) -> list[str]:
    """A grid point outside the window (beyond_limit above the limit, below_floor below the
    floor; the 1.6.2 rule): no head, ``reason``, the cut's elements and the assigned-flow nodes
    the bound counts (id order), limitFlow the bound exactly and passedFlow 0 (the cut passes
    nothing that way), and a message saying no steady state carries the flow and naming each
    element of the cut."""
    failures = []
    got = {k: point[k] for k in ("head", "converged", "reason", "openHead", "openHeadBound")}
    want: dict[str, Any] = {
        "head": None,
        "converged": False,
        "reason": reason,
        "openHead": None,
        "openHeadBound": None,
    }
    if got != want:
        failures.append(f"{got}")
    if sorted(point["componentIds"]) != sorted(cut):
        failures.append(f"componentIds {point['componentIds']} vs the cut {cut}")
    if point["assignedFlowNodeIds"] != list(nodes):
        failures.append(f"assignedFlowNodeIds {point['assignedFlowNodeIds']}")
    if not (same(point["limitFlow"], bound) and same(point["passedFlow"], 0.0)):
        failures.append(f"limit {point['limitFlow']!r}, passed {point['passedFlow']!r}")
    message = point["message"]
    if "no steady state" not in message.lower() or any(f"'{c}'" not in message for c in cut):
        failures.append(f"message {message!r}")
    return [f"Q {point['flow']!r}: {f}" for f in failures]


VERTICAL_FIELDS: dict[str, Any] = {
    "head": None,
    "converged": False,
    "reason": "valve_at_switch",
    "assignedFlowNodeIds": [],
    "limitFlow": None,
    "passedFlow": None,
    "startsTried": [],
}
"""The fields every vertical carries: no head, valve_at_switch, none of the bounds' data."""


def claim_failures(
    point: dict[str, Any], *, flow: float, cut: tuple[str, ...], bound: str, marker: str
) -> list[str]:
    """A vertical claimed at ``flow`` (D6): valve_at_switch naming the cut ``cut`` (the closed
    elements that pass no flow), openHeadBound ``bound``, a finite openHead, no NPSHa; a message
    in the marker phrase ``marker`` that names each element of the cut, says they pass no flow,
    quotes every head as "at or above" within D6 of openHead, never says that no steady state
    carries the flow or that there is no way through, names no decision ("D6": the review of
    the prototype, BC-R4), and, naming one element, says "it", not "them" (BC-R5)."""
    failures = []
    if not flow_ok(point.get("flow"), flow):
        failures.append(f"flow {point.get('flow')!r} vs {flow!r}")
    want = {**VERTICAL_FIELDS, "componentIds": list(cut), "openHeadBound": bound}
    got = {k: point.get(k, "missing") for k in want}
    if got != want:
        failures.append(f"{got}")
    if point.get("npshAvailable") is not None:
        failures.append(f"npshAvailable {point.get('npshAvailable')!r}")
    open_head = point.get("openHead")
    if not isinstance(open_head, float | int) or not math.isfinite(open_head):
        failures.append(f"openHead {open_head!r}")
        open_head = math.nan
    message = point.get("message", "")
    text = message.lower()
    quoted = [float(v) for v in AT_OR_ABOVE.findall(text)]
    if (
        marker not in message
        or any(f"'{c}'" not in message for c in cut)
        or NO_FLOW.search(text) is None
        or "no steady state" in text
        or "no way through" in text
        or "D6" in message
        or (len(cut) == 1 and THEM.search(text) is not None)
        or not all(head_ok(v, open_head) for v in quoted)
    ):
        failures.append(f"message {message!r}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def lower_failures(
    point: dict[str, Any], *, flow: float, foot: float, cut: tuple[str, ...]
) -> list[str]:
    """The one-sided vertical at the flow limit ('lower', ``claim_failures``) with openHead the
    closed-form foot (D6), the message quoting it "at or above"."""
    failures = claim_failures(point, flow=flow, cut=cut, bound="lower", marker=AT_THE_LIMIT)
    if not head_ok(point.get("openHead"), foot):
        failures.append(f"openHead {point.get('openHead')!r} vs the closed-form foot {foot!r}")
    if not AT_OR_ABOVE.findall(point.get("message", "").lower()):
        failures.append(f"the message quotes no foot: {point.get('message')!r}")
    return failures


def both_failures(
    point: dict[str, Any], *, flow: float, cut: tuple[str, ...], marker: str
) -> list[str]:
    """'both' (``claim_failures``), its message saying any head holds; openHead foot-independent
    (no closed form: any head holds)."""
    failures = claim_failures(point, flow=flow, cut=cut, bound="both", marker=marker)
    if ANY_HEAD not in point.get("message", ""):
        failures.append(f"the message does not say any head holds: {point.get('message')!r}")
    return failures


def no_claim_failures(point: dict[str, Any], *, flow: float) -> list[str]:
    """The refusal: at ``flow`` (D6), no head and no vertical (no openHead, no openHeadBound),
    the point keeping its solve's ``not_converged`` and its words ("not converged: …")."""
    failures = []
    if not flow_ok(point.get("flow"), flow):
        failures.append(f"flow {point.get('flow')!r} vs {flow!r}")
    want: dict[str, Any] = {
        "head": None,
        "converged": False,
        "reason": "not_converged",
        "openHead": None,
        "openHeadBound": None,
        "assignedFlowNodeIds": [],
        "limitFlow": None,
        "passedFlow": None,
    }
    got = {k: point.get(k, "missing") for k in want}
    if got != want:
        failures.append(f"{got}")
    message = point.get("message", "")
    if not message.startswith("not converged: ") or "undetermined" in message:
        failures.append(f"message {message!r}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def pump_at(state: dict[str, Any], flow: float, head: float) -> list[str]:
    """The solve converged with PU running at (flow, head), D6."""
    if not state["converged"]:
        return [f"not converged: {state['convergence']['message']}"]
    pu = state["pumpResults"]["PU"]
    failures = []
    if pu["status"] != "running":
        failures.append(f"PU {pu['status']}")
    if not flow_ok(pu["operatingFlow"], flow):
        failures.append(f"PU flow {pu['operatingFlow']!r} vs {flow!r}")
    if not head_ok(pu["operatingHead"], head):
        failures.append(f"PU head {pu['operatingHead']!r} vs {head!r}")
    return failures


def idle_failures(state: dict[str, Any], cid: str) -> list[str]:
    """``cid`` passes nothing in a converged solve: no result (closed off, no computed pressure:
    TSD §5.6) or zero flow (D6) in a state that is not open."""
    valve = state["valveResults"].get(cid)
    if valve is None:
        return []
    if not flow_ok(valve["flow"], 0.0) or valve["state"] == "open":
        return [f"{cid} {valve['state']} passing {valve['flow']!r}"]
    return []


def open_failures(state: dict[str, Any], cid: str, flow: float) -> list[str]:
    """``cid`` is open passing ``flow`` (D6) in a converged solve."""
    valve = state["valveResults"][cid]
    if valve["state"] != "open" or not flow_ok(valve["flow"], flow):
        return [f"{cid} {valve['state']} passing {valve['flow']!r} vs {flow!r}"]
    return []


def does_not_converge(state: dict[str, Any]) -> None:
    """No steady state exists, so the solve does not converge and flags it."""
    assert state["converged"] is False, state["pumpResults"]
    assert "NOT_CONVERGED" in [f["code"] for f in state["flags"]]


def default_curve(api: Api, project: Project, q: float) -> tuple[list[dict[str, Any]], int]:
    """The default range's 41 points (0 to 0.048 m³/s), with q between two of them: the points and
    the index of the first above q."""
    response = api.curve(project)
    points = response["points"]
    assert response["flowRange"]["max"] == pytest.approx(DEFAULT_FLOW_MAX, rel=1.0e-15)
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    k = between([p["flow"] for p in points], q)
    assert k >= 5
    assert DEFAULT_POINTS - k >= 5
    for p in points:
        assert abs(p["flow"] - q) >= CLEARANCE * q, f"grid flow {p['flow']} is too close to {q}"
    return points, k


def the_limit_point(api: Api, project: Project, q: float) -> dict[str, Any]:
    """The default range's one limit point, at q, between the grid flows around it."""
    response = api.curve(project)
    flows = [p["flow"] for p in response["points"]]
    k = between(flows, q)
    [at] = response["limitPoints"]
    assert flows[k - 1] < at["flow"] < flows[k], (at["flow"], flows[k - 1], flows[k])
    point: dict[str, Any] = at
    return point


def on_the_limit(api: Api, project: Project, q: float) -> list[dict[str, Any]]:
    """Five points from 0 to 2q, whose middle one is q exactly; no limit point (none is left
    inside the range off the grid)."""
    assert np.linspace(0.0, 2.0 * q, 5)[2] == q
    response = api.curve(project, flowMin=0.0, flowMax=2.0 * q, numPoints=5)
    points: list[dict[str, Any]] = response["points"]
    check_grid(points, 0.0, 2.0 * q, 5)
    assert points[2]["flow"] == q
    assert response["limitPoints"] == []
    return points


# --------------------------------------------------------------------------- 1: the PSV's foot


def psv_foot_grid_failures(points: list[dict[str, Any]], net: dc.PsvFoot) -> list[str]:
    """Below d no steady state (V1 passing forward flow closes VP), above d beyond_limit (V1, D1,
    limitFlow d, passedFlow 0)."""
    failures = []
    for point in points:
        if point["flow"] < net.limit:
            failures += no_steady_state_failures(point)
        else:
            failures += bound_failures(
                point, reason="beyond_limit", cut=net.cut_ids, nodes=net.node_ids, bound=net.limit
            )
    return failures


@pytest.mark.parametrize("listing", LISTINGS)
def test_psv_foot_limit_point_is_the_vertical_from_the_psv_s_switch(api: Api, listing: str) -> None:
    """The default range: d = 0.0174 m³/s lies between the grid flows 0.0168 and 0.0180, so
    limitPoints holds one point, at d: valve_at_switch, 'lower', openHead H_foot = 18.8967 m (the
    head across PU at which VP's inlet reaches its setting, closed form, D6), naming the cut {V1}
    the beyond_limit points name; the grid below d has no head (no steady state), above d
    beyond_limit."""
    net = dc.PsvFoot()
    net.check_inputs()
    points, _ = default_curve(api, net.project(listing=listing), net.limit)
    failures = psv_foot_grid_failures(points, net)
    at = the_limit_point(api, net.project(listing=listing), net.limit)
    failures += lower_failures(at, flow=net.limit, foot=net.open_head(), cut=net.cut_ids)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("listing", ORDERS)
def test_psv_foot_grid_point_on_the_limit_is_the_vertical(api: Api, listing: str) -> None:
    """Five points from 0 to 2d, whose middle one is d exactly: that grid point is the same
    vertical (D10, 1.6.3: a grid flow at the limit takes the limit point's test), so limitPoints
    is empty (no floor); the other points as in the default range."""
    net = dc.PsvFoot()
    points = on_the_limit(api, net.project(listing=listing), net.limit)
    failures = psv_foot_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    failures += lower_failures(points[2], flow=net.limit, foot=net.open_head(), cut=net.cut_ids)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "above",
    [
        pytest.param(0.25, id="+0.25 m"),
        pytest.param(10.0, id="+10 m"),
        pytest.param(100.0, id="+100 m"),
    ],
)
def test_psv_foot_pins_at_and_above_the_foot_hold(api: Api, above: float) -> None:
    """PU on a straight curve through (d, H_foot + ``above``) (``dc.pin_curve``): every steady
    state has PU at d, and this head holds there with VP open and V1 closed (``held_problem``):
    PU runs at (d, H_t). 0.25 m lies past D6's allowance at the foot (0.094 m), so the foot is
    no higher than the API's openHead may be."""
    net = dc.PsvFoot()
    pinned = net.open_head() + above
    assert net.held_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dc.pin_curve(net.d, pinned)))
    failures = pump_at(state, net.d, pinned)
    if state["converged"]:
        failures += open_failures(state, "VP", net.d) + idle_failures(state, "V1")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "below",
    [
        pytest.param(0.25, id="-0.25 m"),
        pytest.param(1.0, id="-1 m"),
        pytest.param(5.0, id="-5 m"),
    ],
)
def test_psv_foot_pins_below_the_foot_do_not_hold(api: Api, below: float) -> None:
    """PU on a straight curve through (d, H_foot − ``below``): every steady state would have PU
    at d (a forward flow through V1 closes VP), where VP's inlet would lie below its setting and
    VP could not pass D1's demand: no steady state exists at any flow, so the solve does not
    converge. 0.25 m lies past D6's allowance: the foot is no lower than openHead may be."""
    net = dc.PsvFoot()
    pinned = net.open_head() - below
    does_not_converge(api.solve(net.project(duty_curve=dc.pin_curve(net.d, pinned))))


def test_psv_foot_own_solve_runs_on_the_vertical(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (d, H_a(d)) = (0.0174 m³/s,
    41.98 m), VP open and V1 closed (``PsvFoot.duty``); the limit point's vertical runs through
    it (its openHead below the solve's head)."""
    net = dc.PsvFoot()
    flow, head = net.duty()
    assert head > net.open_head() + 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    if state["converged"]:
        failures += open_failures(state, "VP", net.d) + idle_failures(state, "V1")
    assert not failures, "\n".join(failures)
    limit = the_limit_point(api, net.project(), net.limit)
    assert limit["openHeadBound"] == "lower", limit
    assert limit["openHead"] <= state["pumpResults"]["PU"]["operatingHead"]


def test_a_station_s_duty_point_is_the_vertical_from_the_psv_s_switch(api: Api) -> None:
    """Network 1 with two identical pumps in parallel in PU's place (``dc.StationFoot``; the
    review of the prototype, BC-R9, CLAUDE.md D21): the station runs from S = TS:run_inlet to D =
    TD:run_outlet; the case's duty is the station passing d at the rise H_a(d/2) − h_LA1(d/2) −
    h_LA2(d/2), each member passing d/2. The group system curve over 0 to 0.048 m³/s (41 flows,
    the duty's flow added): the duty's point, at the limit d, is valve_at_switch, 'lower', from
    the same foot as network 1 (the rise in place of the head, D6), naming V1; no limit point
    beside it; the system duty check agrees (the duty on the vertical, its head null); the
    flows below d carry no rise (no steady state), those above are beyond_limit."""
    net = dc.StationFoot()
    flow, rise = net.duty()
    body = {
        "project": as_json(net.project()),
        "pumpIds": list(net.member_ids),
        "curve": "system",
        "flowMin": 0.0,
        "flowMax": DEFAULT_FLOW_MAX,
    }
    response = api.post(GROUP, body)
    PumpGroupCurveResponse.model_validate(response)
    station = response["station"]
    assert (station["inlet"], station["outlet"]) == (net.inlet, net.outlet), station
    assert (station["arrangement"], station["memberIds"]) == ("parallel", list(net.member_ids))
    assert response["converged"] is True, response["message"]
    duty = response["duty"]
    failures = []
    if not (flow_ok(duty["flow"], flow) and head_ok(duty["head"], rise)):
        failures.append(f"duty ({duty['flow']!r}, {duty['head']!r}) vs ({flow!r}, {rise!r})")
    for member in duty["members"]:
        if member["status"] != "running" or not flow_ok(member["flow"], 0.5 * flow):
            failures.append(f"member {member}")
    points = response["systemPoints"]
    [at] = [p for p in points if p["isDuty"]]
    assert at["flow"] == duty["flow"]
    assert len(points) == DEFAULT_POINTS + 1
    check_grid([p for p in points if not p["isDuty"]], 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    for point in points:
        if point["isDuty"]:
            continue
        assert abs(point["flow"] - net.limit) >= CLEARANCE * net.limit, point["flow"]
        if point["flow"] < net.limit:
            failures += no_steady_state_failures(point)
        else:
            failures += bound_failures(
                point, reason="beyond_limit", cut=net.cut_ids, nodes=net.node_ids, bound=net.limit
            )
    failures += lower_failures(
        {**at, "npshAvailable": None}, flow=net.limit, foot=net.open_head(), cut=net.cut_ids
    )
    if response["limitPoints"] != []:
        failures.append(f"limitPoints {response['limitPoints']}")
    check = response["systemDutyCheck"]
    if (check["agrees"], check["head"]) != (True, None):
        failures.append(f"systemDutyCheck {check}")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- 2: any head, no floor


def no_floor_grid_failures(points: list[dict[str, Any]], net: dc.AnyHeadPsv) -> list[str]:
    """Below d no steady state (V1 passes no forward flow), above d beyond_limit."""
    failures = []
    for point in points:
        if point["flow"] < net.limit:
            failures += no_steady_state_failures(point)
        else:
            failures += bound_failures(
                point, reason="beyond_limit", cut=net.cut_ids, nodes=net.node_ids, bound=net.limit
            )
    return failures


@pytest.mark.parametrize("listing", LISTINGS)
def test_a_psv_across_the_cut_holds_any_head_at_the_limit(api: Api, listing: str) -> None:
    """The default range: d = 0.0162 m³/s between the grid flows 0.0156 and 0.0168, one limit
    point at d (no floor): V1, a PSV whose setting lies 16.65 m above its tank, is closed at every
    head across PU, so any head holds: valve_at_switch, 'both', naming V1, the message in the
    flow limit's marker phrase saying any head holds; openHead not asserted (no bound)."""
    net = dc.AnyHeadPsv()
    net.check_inputs()
    points, _ = default_curve(api, net.project(listing=listing), net.limit)
    failures = no_floor_grid_failures(points, net)
    at = the_limit_point(api, net.project(listing=listing), net.limit)
    failures += both_failures(at, flow=net.limit, cut=net.cut_ids, marker=AT_THE_LIMIT)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("pin", ["below R0", "between R0 and the setting", "above the setting"])
def test_a_psv_across_the_cut_pins_at_any_head_hold(api: Api, pin: str) -> None:
    """PU on a straight curve through (d, H_t), H_t putting T1 5 m below R0, between R0 and V1's
    setting, and 20 m above the setting (``AnyHeadPsv.pin_heads``): every steady state has PU at
    d, and V1's rules keep it closed there (``pin_problem``): PU runs at (d, H_t), V1 idle."""
    net = dc.AnyHeadPsv()
    pinned = net.pin_heads()[pin]
    assert net.pin_problem(pinned, "closed") is None
    state = api.solve(net.project(duty_curve=dc.pin_curve(net.d, pinned)))
    failures = pump_at(state, net.d, pinned)
    if state["converged"]:
        failures += idle_failures(state, "V1")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- 3: any head, floor


def floor_grid_failures(points: list[dict[str, Any]], net: dc.AnyHeadFcv0) -> list[str]:
    """Below d below_floor, above d beyond_limit: V1 and D1, limitFlow d, passedFlow 0."""
    failures = []
    for point in points:
        reason = "below_floor" if point["flow"] < net.limit else "beyond_limit"
        failures += bound_failures(
            point, reason=reason, cut=net.cut_ids, nodes=net.node_ids, bound=net.limit
        )
    return failures


@pytest.mark.parametrize("listing", LISTINGS)
def test_an_fcv_of_setpoint_zero_across_the_cut_holds_any_head(api: Api, listing: str) -> None:
    """The default range: d = 0.0186 m³/s between the grid flows 0.0180 and 0.0192 is the limit
    and its floor, one limit point at d: V1 (setpoint 0) passes nothing either way, closed under a
    reverse head and active at zero flow under a forward one, so any head holds: 'both', naming
    V1, in the two-sided marker phrase, in every listing (the proposal §6.3: J2 "in every
    order"); the grid below_floor below d, beyond_limit above."""
    net = dc.AnyHeadFcv0()
    assert net.floor == net.limit
    points, _ = default_curve(api, net.project(listing=listing), net.limit)
    failures = floor_grid_failures(points, net)
    at = the_limit_point(api, net.project(listing=listing), net.limit)
    failures += both_failures(at, flow=net.limit, cut=net.cut_ids, marker=AT_BOTH)
    assert not failures, "\n".join(failures)


def _sentence(message: str) -> str:
    """The message with every number masked and every parenthesis that says why no solve
    converged left out: the sentence's structure."""
    kept, depth, start = [], 0, 0
    pieces: list[tuple[int, int]] = []
    for i, ch in enumerate(message):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                pieces.append((start, i + 1))
    last = 0
    for lo, hi in pieces:
        if "converged" in message[lo:hi]:
            kept.append(message[last:lo].rstrip())
            last = hi
    kept.append(message[last:])
    return NUMBER.sub("#", "".join(kept))


def test_an_fcv_of_setpoint_zero_gives_one_answer_in_every_listing(api: Api) -> None:
    """The eight listings' limit points agree: the same reason, bound and ids, openHeads within
    D6 of each other (any head holds, so any one is a state's head), and one sentence structure
    whether the point's own solve converged or not (the review of the prototype, BC-R7: the
    same words, numbers apart, but for the clause that says no solve converged)."""
    net = dc.AnyHeadFcv0()
    points = [the_limit_point(api, net.project(listing=x), net.limit) for x in dc.LISTINGS]
    keys = ("reason", "openHeadBound", "componentIds", "head")
    data = {
        listing: {k: p[k] for k in keys} for listing, p in zip(dc.LISTINGS, points, strict=True)
    }
    assert len({repr(v) for v in data.values()}) == 1, data
    heads = [p["openHead"] for p in points]
    assert all(head_ok(h, heads[0]) for h in heads), heads
    sentences = {
        listing: _sentence(p["message"]) for listing, p in zip(dc.LISTINGS, points, strict=True)
    }
    assert len(set(sentences.values())) == 1, sentences


@pytest.mark.parametrize(("pin", "status"), [("below R0", "active"), ("above R0", "closed")])
def test_an_fcv_of_setpoint_zero_pins_either_side_hold(api: Api, pin: str, status: str) -> None:
    """PU on a straight curve through (d, H_t), H_t putting T1 5 m below R0 (V1 active at zero
    flow, a forward head across it) and 20 m above (V1 closed): each holds at d
    (``AnyHeadFcv0.pin_problem``), V1 passing nothing."""
    net = dc.AnyHeadFcv0()
    pinned = net.pin_heads()[pin]
    assert net.pin_problem(pinned, status) is None
    state = api.solve(net.project(duty_curve=dc.pin_curve(net.d, pinned)))
    failures = pump_at(state, net.d, pinned)
    if state["converged"]:
        failures += idle_failures(state, "V1")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- 4: the segment


def segment_grid_failures(points: list[dict[str, Any]], net: dc.SegmentClosedCut) -> list[str]:
    """Below q_L no steady state, above q_L beyond_limit (V1; D1 and S3; limitFlow q_L)."""
    failures = []
    for point in points:
        if point["flow"] < net.limit:
            failures += no_steady_state_failures(point)
        else:
            failures += bound_failures(
                point, reason="beyond_limit", cut=net.cut_ids, nodes=net.node_ids, bound=net.limit
            )
    return failures


@pytest.mark.parametrize("listing", LISTINGS)
def test_a_segment_at_a_closed_cut_claims_no_vertical(api: Api, listing: str) -> None:
    """The default range: q_L = d − s = 0.0198 m³/s between the grid flows 0.0192 and 0.0204,
    one limit point at q_L. Only the segment H_low = 20.289 m ≤ H ≤ H_high = 49.249 m holds there
    (VP at its setting below, VR at its setting above, the cut closed at every head of it), so no
    vertical is true: the point claims none and keeps its solve's not_converged."""
    net = dc.SegmentClosedCut()
    net.check_inputs()
    points, _ = default_curve(api, net.project(listing=listing), net.limit)
    failures = segment_grid_failures(points, net)
    at = the_limit_point(api, net.project(listing=listing), net.limit)
    failures += no_claim_failures(at, flow=net.limit)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("listing", ORDERS)
def test_a_segment_at_a_closed_cut_claims_no_vertical_on_the_grid(api: Api, listing: str) -> None:
    """Five points from 0 to 2 q_L, whose middle one is q_L exactly: that grid point claims no
    vertical either and keeps not_converged; limitPoints is empty."""
    net = dc.SegmentClosedCut()
    points = on_the_limit(api, net.project(listing=listing), net.limit)
    failures = segment_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    failures += no_claim_failures(points[2], flow=net.limit)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    ("end", "offset"), [("low", 1.0), ("high", -1.0)], ids=["H_low + 1 m", "H_high - 1 m"]
)
def test_a_segment_s_pins_inside_hold(api: Api, end: str, offset: float) -> None:
    """PU on a straight curve through (q_L, H_t), 1 m inside either end of the segment: every
    steady state has PU at q_L, and this head holds there with VP and VR open and V1 closed
    (``held_problem``): PU runs at (q_L, H_t)."""
    net = dc.SegmentClosedCut()
    pinned = (net.low_head() if end == "low" else net.high_head()) + offset
    assert net.held_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dc.pin_curve(net.limit, pinned)))
    failures = pump_at(state, net.limit, pinned)
    if state["converged"]:
        failures += open_failures(state, "VP", net.d) + open_failures(state, "VR", net.s)
        failures += idle_failures(state, "V1")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    ("end", "offset"), [("high", 1.0), ("low", -1.0)], ids=["H_high + 1 m", "H_low - 1 m"]
)
def test_a_segment_s_pins_outside_do_not_hold(api: Api, end: str, offset: float) -> None:
    """PU on a straight curve through (q_L, H_t), 1 m outside either end: above H_high VR would
    close and leave S3 no way out (a 'lower' from H_low would claim this head), below H_low VP
    would close and starve D1 (an 'upper' from H_high would claim it); no steady state exists at
    any flow, so the solve does not converge."""
    net = dc.SegmentClosedCut()
    pinned = (net.low_head() if end == "low" else net.high_head()) + offset
    does_not_converge(api.solve(net.project(duty_curve=dc.pin_curve(net.limit, pinned))))


def test_a_segment_s_own_solve_runs_inside_it(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (q_L, H_a(q_L)) = (0.0198 m³/s,
    41.08 m), inside the segment, VP and VR open and V1 closed (``SegmentClosedCut.duty``): a
    steady state at the limit, the segment's evidence."""
    net = dc.SegmentClosedCut()
    flow, head = net.duty()
    assert net.low_head() + 1.0 < head < net.high_head() - 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    if state["converged"]:
        failures += open_failures(state, "VP", net.d) + open_failures(state, "VR", net.s)
        failures += idle_failures(state, "V1")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- self-checks


def test_the_closed_forms_and_their_inputs() -> None:
    """The derivations' own consistency (no API): every network's inputs keep its states clear
    (``check_inputs``); network 1's foot is VP's setting head z + p/(ρg) + v²/(2g) plus the lines'
    losses less H_R1, above R0 by more than STATE_MARGIN, its own solve on the vertical; network
    2's V1 setting lies above R0, every pin head kept closed; network 3's floor equals its limit,
    exactly, and its pins keep V1 active below R0 and closed above; network 4's limit is d − s
    exactly, its segment real and its own solve inside it; network 5's foot is network 1's and
    its duty's rise lies above it; and the pin curves are the straight
    lines their docstrings state (``element_laws.pump_head`` on them, to 10⁻⁹ m)."""
    foot = dc.PsvFoot()
    foot.check_inputs()
    v = foot.d / dv.area(dl.BORE)
    assert foot.setting_head(foot.d) == pytest.approx(
        dc.VALVE_ELEVATION + foot.p_vp / (dl.RHO * dv.G) + v * v / (2.0 * dv.G), rel=1.0e-15
    )
    assert foot.open_head() == dc.head_at(foot.low_egl(), foot.d)
    assert foot.low_egl() - dc.H_R0 > el.STATE_MARGIN
    assert foot.duty()[1] > foot.open_head()
    station = dc.StationFoot()
    assert station.open_head() == foot.open_head()
    assert station.duty()[1] > station.open_head() + 1.0
    psv = dc.AnyHeadPsv()
    psv.check_inputs()
    for head in psv.pin_heads().values():
        assert psv.pin_problem(head, "closed") is None
    fcv = dc.AnyHeadFcv0()
    assert fcv.floor == fcv.limit == fcv.d
    assert fcv.pin_problem(fcv.pin_heads()["below R0"], "active") is None
    assert fcv.pin_problem(fcv.pin_heads()["above R0"], "closed") is None
    segment = dc.SegmentClosedCut()
    segment.check_inputs()
    assert segment.limit == exact_sum(segment.d, -segment.s)
    assert segment.low_head() + 1.0 < segment.duty()[1] < segment.high_head() - 1.0
    for flow, head in ((foot.d, foot.open_head() - 5.0), (segment.limit, segment.high_head())):
        curve = dc.pin_curve(flow, head)
        for q in np.linspace(0.0, 1.5 * flow, 13):
            assert abs(el.pump_head(curve, 1.0, float(q)) - dc.pin_head(flow, head, q)) < 1.0e-9
