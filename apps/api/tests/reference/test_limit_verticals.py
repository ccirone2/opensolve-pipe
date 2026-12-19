"""Two limit points of slice B-engine against closed forms, through the public API
(docs/proposals/solver-limits.md §6.1, its reference cases: "the foot check with a standby pump
and discharge check, with its closed-form foot; Q3 with its segment"; CLAUDE.md D6, D9, D10).

Written from the proposal, D10, D9, TSD §5.6, the models (``models/api.py``) and the existing
reference tests by a tester who did not read ``services/``. Every case posts ``POST
/api/v1/system-curve`` or ``POST /api/v1/solve`` through FastAPI's TestClient and checks the
response against the closed forms of ``derivations_limit_verticals`` (the suite's own laws, never
solver code). D6: heads within 0.5 % or 0.01 m, whichever is looser; flows within 0.5 % or Qtol
(10⁻⁸ m³/s); a head a message quotes, within D6 of its closed form.

**The foot check** (B2-3: one of the five layouts ``_lower_may_hold`` refused, which "become
verticals"; ``dl.FootCheckStandby``): PU feeds D1's demand d through an ideal tee T1, beside a
standby path R0 → FC (foot check) → PS (a standby pump on ``curve_b``) → CV2 (its discharge check)
→ T1. At the limit q = d the whole standby path passes nothing, and every head H ≥ H_foot = H_R0 +
s²H₀(0) − H_R1 + h_L1(d) + h_L2(d) = 31.18 m holds (the chain of the three elements' zero-flow
rules, written out in the derivations): the point is valve_at_switch with openHead H_foot,
'lower', naming the cut (the element the beyond_limit points name), as a limit point and as a grid
point exactly at d, in both component orders. Pinned by /solve with PU on a straight curve through
(d, H_t) (proposal §6.1): at H_foot + 10 m and + 100 m PU runs at (d, H_t); at H_foot − 1 m it
lands at the closed-form crossing Q* = 0.02007 m³/s, the standby running, 4.4 % below d. The
network's own solve (PU on ``curve_a``) runs on the vertical, at (d, H_a(d)), 9.41 m above the
foot.

**Q3** (B2-5, the design's network Q3 rebuilt with lines; ``dl.SegmentAtSwitch``): PU through T1
and an ideal FCV VF (q_f) to R2, with an assigned supply S3 (s) entering T1 through an ideal PRV
VP. At the limit q_L = q_f − s, VF at its switch, only the segment H_open ≤ H ≤ H_top holds
(22.52 to 29.84 m): raising the head across PU raises VP's outlet to its setting, beyond which S3
has no way out. So the point keeps one head, H_open (VF held open), with no reason and none of the
why-fields, as a limit point and as a grid point exactly at q_L, in both orders. Pinned by
/solve: at H_open + 4 m and H_top − 0.5 m PU runs at (q_L, H_t), VF active and VP open; at H_top
+ 0.5 m and H_top + 5 m no steady state exists and the solve does not converge; at H_open − 1 m it
lands at the closed-form Q*, VF open. The network's own solve (PU on ``curve_b``) runs inside the
segment, 4.63 m above the point's one head.

Measured at the build's base (``bcdc71d``, 1.6.7 with slices D and A; a ``git archive`` of
HEAD with these two files), on both OpenBLAS kernels (OPENBLAS_CORETYPE unset, SkylakeX here,
and Haswell) with the same verdicts and heads within 4·10⁻¹⁴ m: 9 of the 19 tests fail there.
The foot check's four system-curve tests (limit point and grid point, both orders): the point
keeps the one head H_foot (31.1826 m, the closed form to 10⁻¹⁴ m) with no reason; its own-solve
test, whose solve passes but whose limit point is not the vertical. Q3's four system-curve
tests: the point is valve_at_switch 'lower' from H_open (22.5195 m, the closed form), a claim the
pins refute. The 10 that pass there (the pins, Q3's own solve and the closed forms' self-check)
establish the vertical and the segment the contract states, through /solve, which the slice
does not change.
"""

import itertools
import re
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.api import SystemCurveResponse
from opensolve_pipe.models.project import Project
from tests.reference import derivations as dv
from tests.reference import derivations_limit_verticals as dl
from tests.reference import element_laws as el
from tests.reference.derivations_pumps import curve_a, curve_b

SYSTEM = "/api/v1/system-curve"
SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
IDENTITY = 1.0e-9
DEFAULT_POINTS = 41
CLEARANCE = 0.01
"""A grid flow checked against a closed form or a regime is kept this fraction of the limit
clear of it."""

AT_OR_ABOVE = re.compile(r"at or above (-?\d+(?:\.\d+)?) m(?![\w³²])")
"""The bound of the heads that hold at a switch, as the undetermined-head messages quote it."""
NO_FLOW = re.compile(r"\b(?:no|zero) flow\b")
UNDETERMINED_AT_THE_LIMIT = "is undetermined: at this flow, the flow limit, "
"""The marker phrase the published reason description (``SystemCurvePoint.reason``) gives a
vertical at the flow limit where every element across the cut passes no flow."""

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.92.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.92.{n // 256 % 256}.{n % 256}", 50000))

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
        data = self.post(SYSTEM, {"project": as_json(project), "pumpId": "PU", **flows})
        SystemCurveResponse.model_validate(data)
        return data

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

ORDERS: list[Any] = [
    pytest.param("as listed", id="as listed"),
    pytest.param("reversed", id="reversed"),
]


# --------------------------------------------------------------------------- shared checks


def check_grid(points: list[dict[str, Any]], flow_min: float, flow_max: float, n: int) -> None:
    """``points`` are n evenly spaced flows from flow_min to flow_max, in flow order."""
    assert len(points) == n
    for point, want in zip(points, np.linspace(flow_min, flow_max, n), strict=True):
        assert abs(point["flow"] - want) <= IDENTITY * max(1.0, abs(want)), (point["flow"], want)


def with_a_head_failures(point: dict[str, Any], want: float) -> list[str]:
    """A point with a head: the closed form (D6) and none of the why-fields."""
    failures = []
    if not head_ok(point.get("head"), want):
        failures.append(f"head {point.get('head')!r} vs the closed form {want!r}")
    got = {k: point.get(k, "missing") for k in WITH_A_HEAD}
    if got != WITH_A_HEAD:
        failures.append(f"{got}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def beyond_failures(
    point: dict[str, Any], *, passed: float, limit: float, nodes: tuple[str, ...]
) -> tuple[list[str], list[str]]:
    """A grid point above the flow limit (the 1.6.2 rule, unchanged): no head, beyond_limit,
    the assigned-flow nodes the bound counts, limitFlow ``limit`` and passedFlow ``passed``, a
    message saying no steady state carries the flow and naming each element of the cut. Returns
    the failures and the cut it names (componentIds)."""
    failures = []
    got = {k: point[k] for k in ("head", "converged", "reason")}
    if got != {"head": None, "converged": False, "reason": "beyond_limit"}:
        failures.append(f"{got}")
    cut = list(point["componentIds"])
    if not cut:
        failures.append("names no element of the cut")
    if point["assignedFlowNodeIds"] != list(nodes):
        failures.append(f"assignedFlowNodeIds {point['assignedFlowNodeIds']}")
    if not (same(point["limitFlow"], limit) and same(point["passedFlow"], passed)):
        failures.append(f"limit {point['limitFlow']!r}, passed {point['passedFlow']!r}")
    message = point["message"]
    if "no steady state" not in message.lower() or any(f"'{c}'" not in message for c in cut):
        failures.append(f"message {message!r}")
    return [f"Q {point['flow']!r}: {f}" for f in failures], cut


def vertical_failures(
    point: dict[str, Any], *, flow: float, foot: float, cut: list[str]
) -> list[str]:
    """The vertical at the flow limit (D10, 1.6.3; proposal §6.1 B2-3): at ``flow`` (D6), no
    head, valve_at_switch naming the cut's elements ``cut`` (those open at zero flow, the
    published description's componentIds), openHead the closed-form foot (D6), openHeadBound
    'lower', none of the other reasons' data and no NPSHa; a message in the published marker
    phrase that says the head is undetermined, names each element, says they pass no flow and
    quotes the foot within D6 as the bound "at or above", never that no steady state carries
    the flow or that there is no way through."""
    failures = []
    if not flow_ok(point.get("flow"), flow):
        failures.append(f"flow {point.get('flow')!r} vs {flow!r}")
    want = {
        "head": None,
        "converged": False,
        "reason": "valve_at_switch",
        "componentIds": cut,
        "openHeadBound": "lower",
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
    if not head_ok(point.get("openHead"), foot):
        failures.append(f"openHead {point.get('openHead')!r} vs the closed-form foot {foot!r}")
    message = point.get("message", "")
    text = message.lower()
    quoted = [float(v) for v in AT_OR_ABOVE.findall(text)]
    if (
        UNDETERMINED_AT_THE_LIMIT not in message
        or any(f"'{c}'" not in message for c in cut)
        or NO_FLOW.search(text) is None
        or "no steady state" in text
        or "no way through" in text
        or not quoted
        or not all(head_ok(v, foot) for v in quoted)
    ):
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


# --------------------------------------------------------------------------- the foot check


def foot_grid_failures(
    points: list[dict[str, Any]], net: dl.FootCheckStandby
) -> tuple[list[str], list[list[str]]]:
    """Each grid point clear of d: below it the closed form H_sys(q) with the standby running
    (its states asserted, ``state_problem``); above it beyond_limit, D1 counted, limitFlow d,
    passedFlow 0. Returns the failures and the cuts the beyond_limit points name."""
    failures: list[str] = []
    cuts = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.d) >= CLEARANCE * net.d, f"grid flow {q} is too close to the limit"
        if q > net.d:
            found, cut = beyond_failures(point, passed=0.0, limit=net.d, nodes=net.node_ids)
            failures += found
            cuts.append(cut)
            continue
        problem = net.state_problem(q)
        assert problem is None, (q, problem)
        failures += with_a_head_failures(point, net.head(q))
    return failures, cuts


def standby_idle_failures(state: dict[str, Any]) -> list[str]:
    """The standby path passes nothing in a converged solve: FC, PS and CV2 each either have no
    result (closed off, no computed pressure: TSD §5.6) or pass zero flow (D6)."""
    failures = []
    for cid in ("FC", "CV2"):
        valve = state["valveResults"].get(cid)
        if valve is not None and not flow_ok(valve["flow"], 0.0):
            failures.append(f"{cid} passes {valve['flow']!r}")
    standby = state["pumpResults"].get("PS")
    if standby is not None and not flow_ok(standby["operatingFlow"], 0.0):
        failures.append(f"PS passes {standby['operatingFlow']!r}")
    return failures


def the_cut(cuts: list[list[str]], net: dl.FootCheckStandby) -> list[str]:
    """The one cut every beyond_limit point names: elements of the standby path only."""
    assert cuts, "no grid point above the limit"
    assert all(c == cuts[0] for c in cuts), cuts
    assert cuts[0], "the cut names no element"
    assert set(cuts[0]) <= set(net.standby_ids), cuts[0]
    return cuts[0]


@pytest.mark.parametrize("order", ORDERS)
def test_foot_check_limit_point_is_the_vertical_from_its_foot(api: Api, order: dl.Order) -> None:
    """The default range (0 to 0.048 m³/s, 41 points): d = 0.021 m³/s lies between the grid
    flows 0.0204 and 0.0216, so limitPoints holds one point, at d: valve_at_switch, openHead
    H_foot (closed form, 31.18 m), 'lower', naming the cut the beyond_limit points name, its
    message saying it passes no flow. The grid is as before: H_sys(q) below d with the standby
    running, beyond_limit above it."""
    net = dl.FootCheckStandby()
    response = api.curve(net.project(order=order))
    points = response["points"]
    flow_max = 1.2 * curve_a().points[-1].flow
    assert response["flowRange"]["max"] == pytest.approx(flow_max, rel=1.0e-15)
    check_grid(points, 0.0, flow_max, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    k = int(np.searchsorted(flows, net.d))
    assert flows[k - 1] < net.d < flows[k]
    failures, cuts = foot_grid_failures(points, net)
    cut = the_cut(cuts, net)
    assert sum(p["head"] is not None for p in points) >= 4
    assert sum(p["flow"] > net.d for p in points) >= 5
    [at] = response["limitPoints"]
    failures += vertical_failures(at, flow=net.d, foot=net.open_head(), cut=cut)
    if not flows[k - 1] < at["flow"] < flows[k]:
        failures.append(f"limit point {at['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_foot_check_grid_point_on_the_limit_is_the_vertical(api: Api, order: dl.Order) -> None:
    """Five points from 0 to 2d, whose middle point is d exactly: that grid point is the same
    vertical (D10: "a grid flow at the limit ... take[s] the same test"), so limitPoints is
    empty (no floor); the other grid points are as before."""
    net = dl.FootCheckStandby()
    d = net.d
    assert np.linspace(0.0, 2.0 * d, 5)[2] == d
    response = api.curve(net.project(order=order), flowMin=0.0, flowMax=2.0 * d, numPoints=5)
    points = response["points"]
    check_grid(points, 0.0, 2.0 * d, 5)
    assert points[2]["flow"] == d
    assert response["limitPoints"] == []
    failures, cuts = foot_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    failures += vertical_failures(points[2], flow=d, foot=net.open_head(), cut=the_cut(cuts, net))
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "above", [pytest.param(10.0, id="+10 m"), pytest.param(100.0, id="+100 m")]
)
def test_foot_check_pins_above_the_foot_hold(api: Api, above: float) -> None:
    """PU on a straight curve through (d, H_foot + ``above``) (``dl.pin_curve``): the only
    steady state is PU at d with that head (derivations: below d the curve lies above every
    H_sys(Q) < H_foot), so the vertical's heads hold there; the standby passes nothing."""
    net = dl.FootCheckStandby()
    pinned = net.open_head() + above
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.d, pinned)))
    failures = pump_at(state, net.d, pinned)
    if state["converged"]:
        failures += standby_idle_failures(state)
    assert not failures, "\n".join(failures)


def test_foot_check_pin_below_the_foot_does_not_hold(api: Api) -> None:
    """PU on a straight curve through (d, H_foot − 1 m): no steady state at d (the chain of the
    standby's zero-flow rules needs EGL(T1) ≥ H_R0 + s²H₀(0)), so the solve lands at the
    closed-form crossing Q* below d (``FootCheckStandby.pin_flow``), the standby running and
    passing d − Q*, and Q* lies clear of d by more than D6's flow tolerance."""
    net = dl.FootCheckStandby()
    pinned = net.open_head() - 1.0
    q_star = net.pin_flow(pinned)
    assert net.d - q_star > 2.0 * RELATIVE * net.d
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.d, pinned)))
    failures = pump_at(state, q_star, dl.pin_head(net.d, pinned, q_star))
    if state["converged"]:
        q_s = net.d - q_star
        for cid in ("FC", "CV2"):
            valve = state["valveResults"][cid]
            if valve["state"] != "open" or not flow_ok(valve["flow"], q_s):
                failures.append(f"{cid} {valve['state']} passing {valve['flow']!r} vs {q_s!r}")
        standby = state["pumpResults"]["PS"]
        if standby["status"] != "running" or not flow_ok(standby["operatingFlow"], q_s):
            failures.append(f"PS {standby['status']} at {standby['operatingFlow']!r} vs {q_s!r}")
    assert not failures, "\n".join(failures)


def test_foot_check_own_solve_runs_on_the_vertical(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (d, H_a(d)) (D6), 9.41 m above
    H_foot, the standby passing nothing (``FootCheckStandby.duty``); the limit point's vertical
    runs through it (its openHead at or below the solve's head)."""
    net = dl.FootCheckStandby()
    flow, head = net.duty()
    assert head > net.open_head() + 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    if state["converged"]:
        failures += standby_idle_failures(state)
    assert not failures, "\n".join(failures)
    [limit] = api.curve(net.project())["limitPoints"]
    assert limit["reason"] == "valve_at_switch", limit
    assert limit["openHead"] <= state["pumpResults"]["PU"]["operatingHead"]


# --------------------------------------------------------------------------- Q3


def q3_grid_failures(points: list[dict[str, Any]], net: dl.SegmentAtSwitch) -> list[str]:
    """Each grid point clear of q_L: below it the closed form H_sys(q), VF and VP open (asserted,
    ``state_problem``); above it beyond_limit naming VF, S3 counted, limitFlow q_L, passedFlow
    q_f (the 1.6.2 rule, unchanged)."""
    failures = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.limit) >= CLEARANCE * net.limit, f"grid flow {q} is too close"
        if q > net.limit:
            found, cut = beyond_failures(point, passed=net.q_f, limit=net.limit, nodes=net.node_ids)
            failures += found
            if cut != [net.element_id]:
                failures.append(f"Q {q!r}: the cut {cut}")
            continue
        problem = net.state_problem(q)
        assert problem is None, (q, problem)
        failures += with_a_head_failures(point, net.head(q))
    return failures


@pytest.mark.parametrize("order", ORDERS)
def test_q3_limit_point_keeps_one_head(api: Api, order: dl.Order) -> None:
    """The default range (0 to 0.054 m³/s, 41 points): q_L = 0.021 m³/s lies between the grid
    flows 0.02025 and 0.0216, so limitPoints holds one point, at q_L. Only the segment H_open ≤
    H ≤ H_top (closed forms, 7.32 m tall) holds there, so no 'lower' bound may be claimed: the
    point has the one head H_open, VF held open (B2-5), and none of the why-fields. The grid is as
    before."""
    net = dl.SegmentAtSwitch()
    q_l = net.limit
    assert net.top_head() - net.open_head() > 1.0
    response = api.curve(net.project(order=order))
    points = response["points"]
    flow_max = 1.2 * curve_b().points[-1].flow
    assert response["flowRange"]["max"] == pytest.approx(flow_max, rel=1.0e-15)
    check_grid(points, 0.0, flow_max, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    k = int(np.searchsorted(flows, q_l))
    assert flows[k - 1] < q_l < flows[k]
    assert sum(p["head"] is not None for p in points) >= 4
    assert sum(p["flow"] > q_l for p in points) >= 5
    failures = q3_grid_failures(points, net)
    [limit] = response["limitPoints"]
    if not flow_ok(limit["flow"], q_l) or not flows[k - 1] < limit["flow"] < flows[k]:
        failures.append(f"limit point flow {limit['flow']!r} vs {q_l!r}")
    failures += with_a_head_failures(limit, net.open_head())
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_q3_grid_point_on_the_limit_keeps_one_head(api: Api, order: dl.Order) -> None:
    """Five points from 0 to 2 q_L, whose middle point is q_L exactly: that grid point keeps the
    one head H_open too, so limitPoints is empty; the other points are as before."""
    net = dl.SegmentAtSwitch()
    q_l = net.limit
    assert np.linspace(0.0, 2.0 * q_l, 5)[2] == q_l
    response = api.curve(net.project(order=order), flowMin=0.0, flowMax=2.0 * q_l, numPoints=5)
    points = response["points"]
    check_grid(points, 0.0, 2.0 * q_l, 5)
    assert points[2]["flow"] == q_l
    assert response["limitPoints"] == []
    failures = with_a_head_failures(points[2], net.open_head())
    failures += q3_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    assert not failures, "\n".join(failures)


INSIDE: list[Any] = [
    pytest.param("open", 4.0, id="H_open + 4 m"),
    pytest.param("top", -0.5, id="H_top - 0.5 m"),
]


@pytest.mark.parametrize(("end", "offset"), INSIDE)
def test_q3_pins_inside_the_segment_hold(api: Api, end: str, offset: float) -> None:
    """PU on a straight curve through (q_L, H_t), H_t a few metres above the point's one head or
    just below the segment's top: the only steady state is PU at (q_L, H_t), VF active passing
    q_f and VP open passing s (``SegmentAtSwitch.held_problem`` asserts both rules there)."""
    net = dl.SegmentAtSwitch()
    pinned = (net.open_head() if end == "open" else net.top_head()) + offset
    assert net.held_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.limit, pinned)))
    failures = pump_at(state, net.limit, pinned)
    if state["converged"]:
        vf, vp = state["valveResults"]["VF"], state["valveResults"]["VP"]
        if vf["state"] != "active" or not flow_ok(vf["flow"], net.q_f):
            failures.append(f"VF {vf['state']} passing {vf['flow']!r}")
        if vp["state"] != "open" or not flow_ok(vp["flow"], net.s):
            failures.append(f"VP {vp['state']} passing {vp['flow']!r}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "above", [pytest.param(0.5, id="H_top + 0.5 m"), pytest.param(5.0, id="H_top + 5 m")]
)
def test_q3_pins_above_the_segment_do_not_hold(api: Api, above: float) -> None:
    """PU on a straight curve through (q_L, H_top + ``above``): no steady state exists at any
    flow (derivations: at q_L the head lies above the segment, where VP would close and leave
    S3 no way out; below q_L the curve lies above H_sys; above q_L VF passes no more), so the
    solve does not converge and flags it. A 'lower' vertical from H_open would claim this head."""
    net = dl.SegmentAtSwitch()
    pinned = net.top_head() + above
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.limit, pinned)))
    assert state["converged"] is False, state["pumpResults"]
    assert "NOT_CONVERGED" in [f["code"] for f in state["flags"]]


def test_q3_pin_below_the_segment_does_not_hold(api: Api) -> None:
    """PU on a straight curve through (q_L, H_open − 1 m): no state at q_L, so the solve lands
    at the closed-form crossing Q* below q_L (``SegmentAtSwitch.pin_flow``), VF open passing Q*
    + s, clear of q_L by more than D6's flow tolerance: H_open is the segment's foot."""
    net = dl.SegmentAtSwitch()
    pinned = net.open_head() - 1.0
    q_star = net.pin_flow(pinned)
    assert net.limit - q_star > 2.0 * RELATIVE * net.limit
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.limit, pinned)))
    failures = pump_at(state, q_star, dl.pin_head(net.limit, pinned, q_star))
    if state["converged"]:
        vf = state["valveResults"]["VF"]
        if vf["state"] != "open" or not flow_ok(vf["flow"], q_star + net.s):
            failures.append(f"VF {vf['state']} passing {vf['flow']!r}")
    assert not failures, "\n".join(failures)


def test_q3_own_solve_runs_inside_the_segment(api: Api) -> None:
    """The network's own solve, PU on ``curve_b``: PU runs at (q_L, H_b(q_L)) (D6), between
    H_open and H_top by more than STATE_MARGIN at each end, VF active and VP open
    (``SegmentAtSwitch.duty``): a steady state at a head above the point's one head, the
    segment's evidence (proposal §6.1 B2-5)."""
    net = dl.SegmentAtSwitch()
    flow, head = net.duty()
    assert net.open_head() + 1.0 < head < net.top_head() - 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    if state["converged"]:
        if state["valveResults"]["VF"]["state"] != "active":
            failures.append(f"VF {state['valveResults']['VF']}")
        if state["valveResults"]["VP"]["state"] != "open":
            failures.append(f"VP {state['valveResults']['VP']}")
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- self-checks


def test_the_closed_forms_end_at_their_limits() -> None:
    """The derivations' own consistency (no API): each curve's closed form tends to the point's
    head at the limit (within 10⁻⁶ m at limit·(1 − 10⁻⁹): the standby's flow, PS's fall below
    its shutoff head and the losses vanish; VF's flow tends to q_f), so the vertical (the foot
    check) and the one head (Q3) stand on the curve's end; the foot is s²H₀(0) + h_L1(d) +
    h_L2(d) with s²H₀(0) ``curve_b``'s first point; Q3's segment is real (its top more than 1 m
    above its foot, VP's setting written out as z + p/(ρg) + v²/(2g)); and the pin curves are the
    straight lines their docstrings state (``element_laws.pump_head`` on them, to 10⁻⁹ m)."""
    foot = dl.FootCheckStandby()
    assert abs(foot.head(foot.d * (1.0 - 1.0e-9)) - foot.open_head()) < 1.0e-6
    assert foot.shutoff() == curve_b().points[0].head
    assert curve_b().points[0].flow == 0.0
    assert foot.open_head() == (
        dl.FOOT_H_R0 + curve_b().points[0].head - dl.FOOT_H_R1 + foot.pump_lines(foot.d)
    )
    q3 = dl.SegmentAtSwitch()
    assert abs(q3.head(q3.limit * (1.0 - 1.0e-9)) - q3.open_head()) < 1.0e-6
    assert q3.top_head() - q3.open_head() > 1.0
    v = q3.s / dv.area(dl.BORE)
    assert q3.setting_head() == pytest.approx(
        1.0 + q3.p_vp / (dl.RHO * dv.G) + v * v / (2.0 * dv.G), rel=1.0e-15
    )
    for flow, head in ((foot.d, foot.open_head() - 1.0), (q3.limit, q3.top_head() + 5.0)):
        curve = dl.pin_curve(flow, head)
        for q in np.linspace(0.0, 1.5 * flow, 13):
            assert abs(el.pump_head(curve, 1.0, float(q)) - dl.pin_head(flow, head, q)) < 1.0e-9
