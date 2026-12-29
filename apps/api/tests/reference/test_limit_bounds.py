"""Three limit points of slice B-bounds against closed forms, through the public API
(docs/proposals/solver-limits.md §6.2: B1-1, B1-3 and B1-4's refusal reference case; CLAUDE.md
D6, D9, D10).

Written from the proposal, D10, D9, TSD §5.6, the models (``models/api.py``) and the existing
reference tests by a tester who did not read ``services/``. Every case posts ``POST
/api/v1/system-curve`` or ``POST /api/v1/solve`` through FastAPI's TestClient and checks the
response against the closed forms of ``derivations_limit_bounds`` (the suite's own laws, never
solver code). D6: heads within 0.5 % or 0.01 m, whichever is looser; flows within 0.5 % or Qtol
(10⁻⁸ m³/s); a head a message quotes, within D6 of its closed form. A flow limit or floor that is
a sum of setpoints and assigned flows is checked to 10⁻⁹ relative (``same``): the bound is exact,
not found by a search.

**B1-1, the least cut** (``lb.LeastCut``): PU feeds a header T1 that a supply S1 (s) joins; from
T1 two paths of two ideal FCVs in series run to reservoirs at one level, path A through A1 (small)
then A2 (large), path B through B1 (large) then B2 (small), with a demand DB (d) between B1 and B2.
By Gale's theorem the flow limit is the least of four cuts, q_L = a1 + b2 + d − s = 0.010 m³/s
(the cut {A1, B2}, counting S1 and DB), while the two cuts bordering the pump give 0.034 and
0.029 m³/s: the smaller of those two overstates the limit almost threefold. The limit point lies
at q_L exactly, and every grid flow above q_L is beyond_limit with limitFlow q_L, naming A1 and
B2; at q_L, A1 is at its switch with B2 active, so the point is the vertical from H_foot =
25.775 m, 'lower', A1 named. Pinned by /solve: at H_foot + 10 m and + 100 m PU runs at (q_L,
H_t); at H_foot − 1 m it lands at the closed-form crossing, 3 % below q_L. The network's own
solve runs on the vertical, at (q_L, 44.0 m).

**B1-3, the floor mirror** (``lb.FloorMirror``): PU feeds a demand D1 (d) through T1, beside a
check-valved overflow CV to a tank R2 57 m above R1. The floor is d (CV passes nothing back), and
at d every head at or below H_top = H_R2 − H_R1 + h_L1(d) + h_L2(d) = 57.619 m holds and none
above: the floor's point is the vertical down from H_top, valve_at_switch, 'upper', CV named, the
message in the floor's marker phrase ("is undetermined: at this flow, the floor, ") quoting
H_top as "at or below", as a limit point and as a grid point exactly at d, in both component
orders. Pinned by /solve: at H_top − 0.01 m (D6 below the top), − 1 m and − 30 m PU runs at (d,
H_t), CV closed; at H_top + 1 m and + 10 m it lands at the closed-form crossing above d, CV open.
The network's own solve runs at (d, 42.80 m), 14.82 m below H_top, on the vertical.

**B1-4's refusal** (``lb.BoundedBelow``, the proposal's "H2 with a PRV between TS and the
suction (250 kPa, R0 40 m)"): a supply S1 enters TS, beside a check-valved tank R1 (20 m), and
reaches PU's suction through a PRV VP; PU feeds a demand D1 equal to the supply through TD,
beside an FCV V1 from a tank R0 (40 m). The floor and the limit are both Q0 = 0.021 m³/s (CVa
and V1 pass nothing back), so every steady state has PU at Q0; the heads that hold there are H ≥
H_low = 15.299 m, VP active at its setting at the bottom: bounded below, so not every head
holds and the point claims no 'both', and keeps the head its solve finds, which must be one of
those (which one is the solver's path, pinned as such by ``tests/unit/test_limit_point_path.py``,
never here). H_kept = 21.763 m is the one with CVa, V1 and VP all open. Grid points below Q0 are
below_floor (CVa, S1), above it beyond_limit (V1, D1). Pinned by /solve: at H_kept − 2 m, − 4 m,
H_low + 1 m and H_kept + 10 m PU runs at (Q0, H_t); at H_low − 1 m and H_kept − 10 m no steady
state exists and the solve does not converge.

Measured at the slice's base (``31c0180``, B-engine, 1.6.7; a ``git archive`` of its
``apps/api/src`` on PYTHONPATH with these two files), on both OpenBLAS kernels (OPENBLAS_CORETYPE
unset, SkylakeX here, and Haswell) with the same verdicts, heads within 10⁻¹² m of each other:
18 of the 36 tests fail there, each on the slice's subject.

- The least cut, 9: the base bounds the flow by the smaller bordering cut, 0.029 m³/s ({A2,
  B2}, passedFlow 0.035), so its one limit point sits at 0.029 (not_converged); the grid points
  from 0.0108 to 0.0288 are not_converged (statuses oscillating, or the supply meeting the forced
  flow in a part no reservoir reaches) and those above 0.029 name {A2, B2} with limitFlow 0.029;
  the grid point at q_L is not_converged, naming A1 and B2 (and PU on Haswell, or reversed). Its
  grid heads below q_L equal the closed forms to 3·10⁻¹⁴ m.
- The floor mirror, 5: the floor's point (a limit point, or the grid point at d) keeps the one
  head H_top (57.6186 m, the closed form to 2·10⁻¹² m) with no reason.
- BoundedBelow, 4: the suction's closure gives no floor (s − c < 0), so the grid points below Q0
  are not_converged ("no reservoir or reference node reaches assigned-flow node 'S1'", or the
  supply and the forced flow meeting in a part no reservoir reaches); its limit point and the grid
  point at Q0 keep H_kept (to 10⁻¹⁴ m), a head on the ray, the answer this slice must keep (a
  guard).

The 18 that pass there are the pins and the own solves through /solve, which the slice does not
change, BoundedBelow's limit point (the guard) and the closed forms' self-check.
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
from tests.reference import derivations_limit_bounds as lb
from tests.reference import derivations_limit_verticals as dl
from tests.reference import element_laws as el
from tests.reference.derivations_pumps import curve_a

SYSTEM = "/api/v1/system-curve"
SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
IDENTITY = 1.0e-9
DEFAULT_POINTS = 41
DEFAULT_FLOW_MAX = 1.2 * curve_a().points[-1].flow
"""m³/s: 1.2 × curve_a's largest flow × PU's speed 1 (the request's documented default)."""
CLEARANCE = 0.01
"""A grid flow checked against a closed form or a regime is kept this fraction of the limit
clear of it."""

AT_OR_ABOVE = re.compile(r"at or above (-?\d+(?:\.\d+)?) m(?![\w³²])")
"""The bound of the heads that hold at a switch, as the undetermined-head messages quote it."""
AT_OR_BELOW = re.compile(r"at or below (-?\d+(?:\.\d+)?) m(?![\w³²])")
"""The bound of the heads that hold at a floor's vertical (the mirror, proposal §6.2 B1-3)."""
NO_FLOW = re.compile(r"\b(?:no|zero) flow\b")
UNDETERMINED_AT_THE_FLOOR = "is undetermined: at this flow, the floor, "
"""The floor's marker phrase (proposal §6.2 B1-3: "the words test gains the floor's marker
phrase ("at this flow, the floor, ")"), the mirror of 1.6.3's "at this flow, the flow limit, "."""
SWITCH = "the head across the pump is undetermined"
"""How a control valve's switch message begins (``test_fcv_limit_points.switch_failures``)."""

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.89.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.89.{n // 256 % 256}.{n % 256}", 50000))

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


def between(flows: list[float], q: float) -> int:
    """The index k of the first grid flow above q, with flows[k − 1] < q < flows[k]."""
    k = int(np.searchsorted(flows, q))
    assert 0 < k < len(flows), (q, flows)
    assert flows[k - 1] < q < flows[k], (q, flows)
    return k


def with_a_head_failures(point: dict[str, Any], want: float) -> list[str]:
    """A point with a head: the closed form (D6) and none of the why-fields."""
    failures = []
    if not head_ok(point.get("head"), want):
        failures.append(f"head {point.get('head')!r} vs the closed form {want!r}")
    got = {k: point.get(k, "missing") for k in WITH_A_HEAD}
    if got != WITH_A_HEAD:
        failures.append(f"{got}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def on_the_ray_failures(point: dict[str, Any], low: float) -> list[str]:
    """A point with a head where every head from ``low`` up holds: its head is one of them (at
    ``low`` itself within D6), with none of the why-fields. Which one is not the closed form's."""
    head = point.get("head")
    failures = []
    if head is None or not (head >= low or head_ok(head, low)):
        failures.append(f"head {head!r} is not on the ray from {low!r}")
    got = {k: point.get(k, "missing") for k in WITH_A_HEAD}
    if got != WITH_A_HEAD:
        failures.append(f"{got}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


def bound_failures(
    point: dict[str, Any],
    *,
    reason: str,
    cut: tuple[str, ...],
    nodes: tuple[str, ...],
    bound: float,
    passed: float,
) -> list[str]:
    """A grid point outside the window (beyond_limit above the limit, below_floor below the
    floor; the 1.6.2 rule, its bound now the least cut's): no head, ``reason``, the cut's
    elements (in any order) and the assigned-flow nodes the bound counts (id order), limitFlow
    the bound and passedFlow what the cut passes, both exactly (sums of inputs), and a message
    saying no steady state carries the flow and naming each element of the cut."""
    failures = []
    got = {k: point[k] for k in ("head", "converged", "reason", "openHead", "openHeadBound")}
    want = {
        "head": None,
        "converged": False,
        "reason": reason,
        "openHead": None,
        "openHeadBound": None,
    }
    if got != want:
        failures.append(f"{got}")
    if sorted(point["componentIds"]) != sorted(cut):
        failures.append(f"componentIds {point['componentIds']} vs the cut {list(cut)}")
    if point["assignedFlowNodeIds"] != list(nodes):
        failures.append(f"assignedFlowNodeIds {point['assignedFlowNodeIds']} vs {list(nodes)}")
    if not (same(point["limitFlow"], bound) and same(point["passedFlow"], passed)):
        failures.append(
            f"limitFlow {point['limitFlow']!r} vs {bound!r}, "
            f"passedFlow {point['passedFlow']!r} vs {passed!r}"
        )
    message = point["message"]
    if "no steady state" not in message.lower() or any(f"'{c}'" not in message for c in cut):
        failures.append(f"message {message!r}")
    return [f"Q {point['flow']!r}: {f}" for f in failures]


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


def valve_failures(state: dict[str, Any], want: dict[str, tuple[str, float]]) -> list[str]:
    """Each named valve of a converged solve in the state given, passing the flow given (D6)."""
    if not state["converged"]:
        return []
    failures = []
    for cid, (valve_state, flow) in want.items():
        got = state["valveResults"][cid]
        if got["state"] != valve_state or not flow_ok(got["flow"], flow):
            failures.append(f"{cid} {got['state']} passing {got['flow']!r} vs {valve_state} {flow}")
    return failures


# --------------------------------------------------------------------------- B1-1: LeastCut


def least_cut_grid_failures(points: list[dict[str, Any]], net: lb.LeastCut) -> list[str]:
    """Each grid point clear of q_L: below it the closed form H_sys(q), B2 active and A1, A2, B1
    open (asserted, ``state_problem``); above it beyond_limit with the least cut's bound."""
    failures: list[str] = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.limit) >= CLEARANCE * net.limit, f"grid flow {q} is too close"
        if q > net.limit:
            failures += bound_failures(
                point,
                reason="beyond_limit",
                cut=net.cut_ids,
                nodes=net.node_ids,
                bound=net.limit,
                passed=net.passed,
            )
            continue
        problem = net.state_problem(q)
        assert problem is None, (q, problem)
        failures += with_a_head_failures(point, net.head(q))
    return failures


def switch_failures(point: dict[str, Any], net: lb.LeastCut) -> list[str]:
    """The point at q_L: its flow q_L exactly, no head, valve_at_switch naming A1 alone (the one
    FCV of the cut at its switch; B2 is active there by 8.19 m), openHead H_foot (D6), 'lower',
    none of the other reasons' data, no NPSHa, and a message that says the head is undetermined
    (not that no steady state carries the flow), names A1 and quotes H_foot as "at or above"."""
    failures = []
    if not same(point.get("flow"), net.limit):
        failures.append(f"flow {point.get('flow')!r} vs the maximum flow {net.limit!r}")
    want = {
        "head": None,
        "converged": False,
        "reason": "valve_at_switch",
        "componentIds": [net.switch_id],
        "openHeadBound": "lower",
        "assignedFlowNodeIds": [],
        "limitFlow": None,
        "passedFlow": None,
        "startsTried": [],
        "npshAvailable": None,
    }
    got = {k: point.get(k, "missing") for k in want}
    if got != want:
        failures.append(f"{got}")
    foot = net.open_head()
    if not head_ok(point.get("openHead"), foot):
        failures.append(f"openHead {point.get('openHead')!r} vs the closed-form foot {foot!r}")
    message = point.get("message", "")
    text = message.lower()
    quoted = [float(v) for v in AT_OR_ABOVE.findall(text)]
    if (
        not text.startswith(SWITCH)
        or f"'{net.switch_id}'" not in message
        or "no steady state" in text
        or "no way through" in text
        or not quoted
        or not all(head_ok(v, foot) for v in quoted)
    ):
        failures.append(f"message {message!r}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


@pytest.mark.parametrize("order", ORDERS)
def test_least_cut_grid_beyond_the_maximum_flow_has_no_steady_state(
    api: Api, order: dl.Order
) -> None:
    """The default range (0 to 0.048 m³/s, 41 points): below q_L = 0.010 m³/s the closed form
    H_sys(q); every grid flow above q_L is beyond_limit with limitFlow q_L (= a1 + b2 + d − s,
    exactly), naming the least cut {A1, B2} with S1 and DB, passedFlow a1 + b2, among them the
    15 between q_L and the smaller bordering cut's 0.029 m³/s."""
    net = lb.LeastCut()
    response = api.curve(net.project(order=order))
    points = response["points"]
    assert response["flowRange"]["max"] == pytest.approx(DEFAULT_FLOW_MAX, rel=1.0e-15)
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    between(flows, net.limit)
    assert sum(p["flow"] < net.limit for p in points) >= 5
    assert sum(net.limit < p["flow"] < net.bordering_bound() for p in points) >= 15
    failures = least_cut_grid_failures(points, net)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_least_cut_limit_point_is_at_the_maximum_flow(api: Api, order: dl.Order) -> None:
    """The default range: q_L = 0.010 m³/s lies between the grid flows 0.0096 and 0.0108, the
    floor (d − s < 0) below the range, so limitPoints holds exactly one point, at q_L exactly (a
    sum of setpoints and assigned flows, a2 + b2 + d − s = 0.029, the smaller bordering cut, is
    no limit), and a steady state carries that flow: the point is no beyond_limit,
    no_steady_state_found or not_converged."""
    net = lb.LeastCut()
    response = api.curve(net.project(order=order))
    flows = [p["flow"] for p in response["points"]]
    k = between(flows, net.limit)
    [at] = response["limitPoints"]
    failures = []
    if not same(at["flow"], net.limit):
        failures.append(f"limit point {at['flow']!r} vs the maximum flow {net.limit!r}")
    if not flows[k - 1] < at["flow"] < flows[k]:
        failures.append(f"limit point {at['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    if at["reason"] in ("beyond_limit", "no_steady_state_found", "not_converged"):
        failures.append(f"limit point {at['reason']}: {at['message']!r}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_least_cut_limit_point_is_a1_s_switch(api: Api, order: dl.Order) -> None:
    """The one limit point, at q_L: A1 at its switch with B2 active, the vertical from H_foot
    (closed form, 25.775 m), 'lower', A1 named (``switch_failures``); pinned by the tests
    below."""
    net = lb.LeastCut()
    [at] = api.curve(net.project(order=order))["limitPoints"]
    failures = switch_failures(at, net)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_least_cut_grid_point_on_the_limit_is_the_switch(api: Api, order: dl.Order) -> None:
    """Five points from 0 to 2 q_L, whose middle point is q_L exactly: that grid point is A1's
    switch, the same vertical (D10: a grid flow at the limit takes the same test), so
    limitPoints is empty; below it the closed form, above it beyond_limit."""
    net = lb.LeastCut()
    q_l = net.limit
    assert np.linspace(0.0, 2.0 * q_l, 5)[2] == q_l
    response = api.curve(net.project(order=order), flowMin=0.0, flowMax=2.0 * q_l, numPoints=5)
    points = response["points"]
    check_grid(points, 0.0, 2.0 * q_l, 5)
    assert points[2]["flow"] == q_l
    assert response["limitPoints"] == []
    failures = switch_failures(points[2], net)
    failures += least_cut_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "above", [pytest.param(10.0, id="+10 m"), pytest.param(100.0, id="+100 m")]
)
def test_least_cut_pins_above_the_foot_hold(api: Api, above: float) -> None:
    """PU on a straight curve through (q_L, H_foot + ``above``): the only steady state is PU at
    (q_L, H_t), A1 and B2 both active at their setpoints (``LeastCut.held_problem``), A2 and B1
    open: the vertical's heads hold."""
    net = lb.LeastCut()
    pinned = net.open_head() + above
    assert net.held_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.limit, pinned)))
    failures = pump_at(state, net.limit, pinned)
    failures += valve_failures(
        state,
        {
            "A1": ("active", net.a1),
            "A2": ("open", net.a1),
            "B1": ("open", net.b2 + net.d),
            "B2": ("active", net.b2),
        },
    )
    assert not failures, "\n".join(failures)


def test_least_cut_pin_below_the_foot_does_not_hold(api: Api) -> None:
    """PU on a straight curve through (q_L, H_foot − 1 m): no state at q_L (A1 would need a
    negative drop), so the solve lands at the closed-form crossing Q* below q_L
    (``LeastCut.pin_flow``), A1 open passing Q* + s − d − b2 and B2 active, Q* clear of q_L by
    more than D6's flow tolerance: H_foot is the vertical's foot."""
    net = lb.LeastCut()
    pinned = net.open_head() - 1.0
    q_star = net.pin_flow(pinned)
    assert net.limit - q_star > 2.0 * RELATIVE * net.limit
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.limit, pinned)))
    failures = pump_at(state, q_star, dl.pin_head(net.limit, pinned, q_star))
    failures += valve_failures(
        state, {"A1": ("open", net.path_a_flow(q_star)), "B2": ("active", net.b2)}
    )
    assert not failures, "\n".join(failures)


def test_least_cut_own_solve_runs_on_the_vertical(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (q_L, H_a(q_L)) = (0.010, 44.0 m)
    (D6), 18.2 m above H_foot, A1 and B2 active (``LeastCut.duty``); the limit point's vertical
    runs through it (its openHead at or below the solve's head)."""
    net = lb.LeastCut()
    flow, head = net.duty()
    assert head > net.open_head() + 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    failures += valve_failures(state, {"A1": ("active", net.a1), "B2": ("active", net.b2)})
    assert not failures, "\n".join(failures)
    [limit] = api.curve(net.project())["limitPoints"]
    assert limit["reason"] == "valve_at_switch", limit
    assert limit["openHead"] <= state["pumpResults"]["PU"]["operatingHead"]


# --------------------------------------------------------------------------- B1-3: FloorMirror


def floor_grid_failures(points: list[dict[str, Any]], net: lb.FloorMirror) -> list[str]:
    """Each grid point clear of d: below it below_floor (CV and D1, limitFlow d, passedFlow 0);
    above it the closed form H_sys(q), CV open passing q − d (asserted, ``state_problem``)."""
    failures: list[str] = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.d) >= CLEARANCE * net.d, f"grid flow {q} is too close to the floor"
        if q < net.d:
            failures += bound_failures(
                point,
                reason="below_floor",
                cut=(net.element_id,),
                nodes=net.node_ids,
                bound=net.floor,
                passed=0.0,
            )
            continue
        problem = net.state_problem(q)
        assert problem is None, (q, problem)
        failures += with_a_head_failures(point, net.head(q))
    return failures


def upper_vertical_failures(point: dict[str, Any], net: lb.FloorMirror) -> list[str]:
    """The vertical at the floor (proposal §6.2 B1-3): at d (D6), no head, valve_at_switch naming
    CV, openHead H_top (D6), openHeadBound 'upper', none of the other reasons' data and no NPSHa;
    a message in the floor's marker phrase that says the head is undetermined, names CV, says it
    passes no flow and quotes H_top within D6 as the bound "at or below", never that no steady
    state carries the flow or that there is no way through."""
    failures = []
    if not flow_ok(point.get("flow"), net.d):
        failures.append(f"flow {point.get('flow')!r} vs {net.d!r}")
    want = {
        "head": None,
        "converged": False,
        "reason": "valve_at_switch",
        "componentIds": [net.element_id],
        "openHeadBound": "upper",
        "assignedFlowNodeIds": [],
        "limitFlow": None,
        "passedFlow": None,
        "startsTried": [],
        "npshAvailable": None,
    }
    got = {k: point.get(k, "missing") for k in want}
    if got != want:
        failures.append(f"{got}")
    top = net.open_head()
    if not head_ok(point.get("openHead"), top):
        failures.append(f"openHead {point.get('openHead')!r} vs the closed-form top {top!r}")
    message = point.get("message", "")
    text = message.lower()
    quoted = [float(v) for v in AT_OR_BELOW.findall(text)]
    if (
        UNDETERMINED_AT_THE_FLOOR not in message
        or f"'{net.element_id}'" not in message
        or NO_FLOW.search(text) is None
        or "no steady state" in text
        or "no way through" in text
        or not quoted
        or not all(head_ok(v, top) for v in quoted)
    ):
        failures.append(f"message {message!r}")
    return [f"Q {point.get('flow')!r}: {f}" for f in failures]


@pytest.mark.parametrize("order", ORDERS)
def test_floor_mirror_limit_point_is_the_upper_vertical(api: Api, order: dl.Order) -> None:
    """The default range (0 to 0.048 m³/s, 41 points): the floor d = 0.015 m³/s lies between
    the grid flows 0.0144 and 0.0156, with no flow limit, so limitPoints holds one point, at d:
    valve_at_switch, openHead H_top (closed form, 57.619 m), 'upper', naming CV, the element
    the below_floor points name. The grid: below_floor below d, H_sys(q) above it."""
    net = lb.FloorMirror()
    response = api.curve(net.project(order=order))
    points = response["points"]
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    flows = [p["flow"] for p in points]
    k = between(flows, net.d)
    assert sum(p["flow"] < net.d for p in points) >= 5
    assert sum(p["flow"] > net.d for p in points) >= 5
    failures = floor_grid_failures(points, net)
    [at] = response["limitPoints"]
    failures += upper_vertical_failures(at, net)
    if not flows[k - 1] < at["flow"] < flows[k]:
        failures.append(f"limit point {at['flow']!r} not between {flows[k - 1]}, {flows[k]}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_floor_mirror_grid_point_on_the_floor_is_the_vertical(api: Api, order: dl.Order) -> None:
    """Five points from 0 to 2d, whose middle point is d exactly: that grid point is the same
    vertical (proposal §6.2 B1-3's test 4: "a grid flow exactly at the floor gets the same
    answer"), so limitPoints is empty; the other grid points are as before."""
    net = lb.FloorMirror()
    d = net.d
    assert np.linspace(0.0, 2.0 * d, 5)[2] == d
    response = api.curve(net.project(order=order), flowMin=0.0, flowMax=2.0 * d, numPoints=5)
    points = response["points"]
    check_grid(points, 0.0, 2.0 * d, 5)
    assert points[2]["flow"] == d
    assert response["limitPoints"] == []
    failures = upper_vertical_failures(points[2], net)
    failures += floor_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "below",
    [
        pytest.param(0.01, id="-0.01 m"),
        pytest.param(1.0, id="-1 m"),
        pytest.param(30.0, id="-30 m"),
    ],
)
def test_floor_mirror_pins_below_the_top_hold(api: Api, below: float) -> None:
    """PU on a straight curve through (d, H_top − ``below``): the only steady state is PU at
    (d, H_t) with CV closed (derivations: below d no state; above d the curve lies below H_top <
    H_sys), so the vertical's heads hold, down to D6 below its top (−0.01 m, the probe B-engine's
    review asked for) and far below it."""
    net = lb.FloorMirror()
    pinned = net.open_head() - below
    if below >= 1.0:
        assert net.closed_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.d, pinned)))
    failures = pump_at(state, net.d, pinned)
    failures += valve_failures(state, {"CV": ("closed", 0.0)})
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("above", [pytest.param(1.0, id="+1 m"), pytest.param(10.0, id="+10 m")])
def test_floor_mirror_pins_above_the_top_do_not_hold(api: Api, above: float) -> None:
    """PU on a straight curve through (d, H_top + ``above``): no state at d (CV would open), so
    the solve lands at the closed-form crossing Q* above d (``FloorMirror.pin_flow``), CV open
    passing Q* − d, Q* clear of d by more than D6's flow tolerance: H_top is the vertical's top."""
    net = lb.FloorMirror()
    pinned = net.open_head() + above
    q_star = net.pin_flow(pinned)
    assert q_star - net.d > 2.0 * RELATIVE * net.d
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.d, pinned)))
    failures = pump_at(state, q_star, dl.pin_head(net.d, pinned, q_star))
    failures += valve_failures(state, {"CV": ("open", q_star - net.d)})
    assert not failures, "\n".join(failures)


def test_floor_mirror_own_solve_runs_on_the_vertical(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (d, H_a(d)) (D6), 14.82 m below
    H_top, CV closed (``FloorMirror.duty``); the floor point's vertical runs through it (its
    openHead, 'upper', at or above the solve's head), where 1.6.6 to B-engine draw the curve's
    start that far above the operating point."""
    net = lb.FloorMirror()
    flow, head = net.duty()
    assert head < net.open_head() - 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    failures += valve_failures(state, {"CV": ("closed", 0.0)})
    assert not failures, "\n".join(failures)
    [floor] = api.curve(net.project())["limitPoints"]
    assert (floor["reason"], floor["openHeadBound"]) == ("valve_at_switch", "upper"), floor
    assert floor["openHead"] >= state["pumpResults"]["PU"]["operatingHead"]


# --------------------------------------------------------------------------- B1-4: BoundedBelow


def bounded_grid_failures(points: list[dict[str, Any]], net: lb.BoundedBelow) -> list[str]:
    """Each grid point clear of Q0: below it below_floor (the floor's cut {CVa} with S1,
    limitFlow Q0, passedFlow 0); above it beyond_limit (the limit's cut {V1} with D1, limitFlow
    Q0, passedFlow 0)."""
    failures: list[str] = []
    for point in points:
        q = point["flow"]
        assert abs(q - net.q0) >= CLEARANCE * net.q0, f"grid flow {q} is too close to Q0"
        if q < net.q0:
            failures += bound_failures(
                point,
                reason="below_floor",
                cut=(net.floor_id,),
                nodes=net.floor_nodes,
                bound=net.floor,
                passed=0.0,
            )
        else:
            failures += bound_failures(
                point,
                reason="beyond_limit",
                cut=(net.limit_id,),
                nodes=net.limit_nodes,
                bound=net.limit,
                passed=0.0,
            )
    return failures


@pytest.mark.parametrize("order", ORDERS)
def test_bounded_below_limit_point_has_a_head_that_holds(api: Api, order: dl.Order) -> None:
    """The default range: Q0 = 0.021 m³/s, the floor and the limit, lies between the grid flows
    0.0204 and 0.0216, so limitPoints holds one point, at Q0. The heads that hold there are H ≥
    H_low = 15.299 m only (VP reaches its setting), so no 'both' may be claimed: the point keeps
    the head its solve finds (D10), with none of the why-fields. The closed form is the ray: that
    head is on it, whichever it is, and /solve with PU on a steep curve through (Q0, that head)
    runs there."""
    net = lb.BoundedBelow()
    assert net.kept_head() - net.low_head() > 5.0
    response = api.curve(net.project(order=order))
    flows = [p["flow"] for p in response["points"]]
    k = between(flows, net.q0)
    [at] = response["limitPoints"]
    failures = []
    if not (flow_ok(at["flow"], net.q0) and flows[k - 1] < at["flow"] < flows[k]):
        failures.append(f"limit point flow {at['flow']!r} vs {net.q0!r}")
    failures += on_the_ray_failures(at, net.low_head())
    assert not failures, "\n".join(failures)
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.q0, at["head"]), order=order))
    failures = pump_at(state, net.q0, at["head"])
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_bounded_below_grid_is_below_the_floor_and_beyond_the_limit(
    api: Api, order: dl.Order
) -> None:
    """The default range: every grid flow below Q0 is below_floor, the floor Q0 (= s, exactly)
    from the cut {CVa} with S1, which the suction's closure through unlimited arcs misses (it
    gives s − c < 0); every grid flow above Q0 is beyond_limit, the limit Q0 from {V1} with D1."""
    net = lb.BoundedBelow()
    assert net.closure_floor() <= 0.0
    response = api.curve(net.project(order=order))
    points = response["points"]
    check_grid(points, 0.0, DEFAULT_FLOW_MAX, DEFAULT_POINTS)
    assert sum(p["flow"] < net.q0 for p in points) >= 5
    assert sum(p["flow"] > net.q0 for p in points) >= 5
    failures = bounded_grid_failures(points, net)
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("order", ORDERS)
def test_bounded_below_grid_point_on_the_limit_has_a_head_that_holds(
    api: Api, order: dl.Order
) -> None:
    """Five points from 0 to 2 Q0, whose middle point is Q0 exactly: that grid point has a head
    on the ray too (no 'both', no one-sided claim), so limitPoints is empty; the others are
    below_floor and beyond_limit."""
    net = lb.BoundedBelow()
    q0 = net.q0
    assert np.linspace(0.0, 2.0 * q0, 5)[2] == q0
    response = api.curve(net.project(order=order), flowMin=0.0, flowMax=2.0 * q0, numPoints=5)
    points = response["points"]
    check_grid(points, 0.0, 2.0 * q0, 5)
    assert points[2]["flow"] == q0
    assert response["limitPoints"] == []
    failures = on_the_ray_failures(points[2], net.low_head())
    failures += bounded_grid_failures([p for i, p in enumerate(points) if i != 2], net)
    assert not failures, "\n".join(failures)


HOLDING: list[Any] = [
    pytest.param("kept", -2.0, id="H_kept - 2 m"),
    pytest.param("kept", -4.0, id="H_kept - 4 m"),
    pytest.param("low", 1.0, id="H_low + 1 m"),
    pytest.param("kept", 10.0, id="H_kept + 10 m"),
]


@pytest.mark.parametrize(("end", "offset"), HOLDING)
def test_bounded_below_pins_at_or_above_h_low_hold(api: Api, end: str, offset: float) -> None:
    """PU on a straight curve through (Q0, H_t), H_t a few metres below the kept head, just above
    H_low or above the kept head: PU runs at (Q0, H_t) (a state exists, ``held_problem``: CVa
    closed below H_kept, V1 closed above it, VP open), the heads below the kept one that a 'lower'
    claim from it would miss and those above it that an 'upper' would."""
    net = lb.BoundedBelow()
    pinned = (net.kept_head() if end == "kept" else net.low_head()) + offset
    assert net.held_problem(pinned) is None
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.q0, pinned)))
    failures = pump_at(state, net.q0, pinned)
    failures += valve_failures(state, {"VP": ("open", net.q0)})
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    ("end", "offset"),
    [pytest.param("low", -1.0, id="H_low - 1 m"), pytest.param("kept", -10.0, id="H_kept - 10 m")],
)
def test_bounded_below_pins_below_h_low_do_not_hold(api: Api, end: str, offset: float) -> None:
    """PU on a straight curve through (Q0, H_t), H_t below H_low: no steady state exists at any
    flow (every steady state has PU at Q0, the floor and the limit, and at Q0 the suction can rise
    no higher than VP's setting), so the solve does not converge and flags it. A 'both' at Q0
    would claim this head."""
    net = lb.BoundedBelow()
    pinned = (net.kept_head() if end == "kept" else net.low_head()) + offset
    assert pinned < net.low_head() - 0.5
    state = api.solve(net.project(duty_curve=dl.pin_curve(net.q0, pinned)))
    assert state["converged"] is False, state["pumpResults"]
    assert "NOT_CONVERGED" in [f["code"] for f in state["flags"]]


def test_bounded_below_own_solve_runs_above_the_kept_head(api: Api) -> None:
    """The network's own solve, PU on ``curve_a``: PU runs at (Q0, H_a(Q0)) (D6), 18.8 m above
    H_kept, V1 closed and VP open (``BoundedBelow.duty``): a steady state above the kept head,
    so the point is no 'upper' vertical from it either."""
    net = lb.BoundedBelow()
    flow, head = net.duty()
    assert head > net.kept_head() + 1.0
    state = api.solve(net.project())
    failures = pump_at(state, flow, head)
    failures += valve_failures(state, {"V1": ("closed", 0.0), "VP": ("open", net.q0)})
    assert not failures, "\n".join(failures)


# --------------------------------------------------------------------------- self-checks


def test_the_closed_forms_and_the_cuts() -> None:
    """The derivations' own consistency (no API).

    - LeastCut: the four cuts are as the table states and q_L = a1 + b2 + d − s is the least by
      more than 0.018 m³/s; the two bordering cuts' smaller is 0.029; the floor d − s is
      negative; q_L is reached (a1 ≤ a2, b2 + d ≤ b1); H_sys(q) tends to H_foot at q_L; B2 is
      active and A1 open from q = 0 (drop and flow margins).
    - FloorMirror: H_sys(q) tends to H_top as q → d from above.
    - BoundedBelow: the floor and the limit are Q0, the closure's floor s − c ≤ 0; H_kept −
      H_low = h_set,VP(Q0) + h_La(Q0) − H_R1, VP's setting written out as z + p/(ρg) + v²/(2g).
    - The pin curves are the straight lines their docstrings state (to 10⁻⁹ m).
    """
    net = lb.LeastCut()
    bounds = net.cut_bounds()
    want_bounds = {"A1+B1": 0.034, "A1+B2": 0.010, "A2+B1": 0.053, "A2+B2": 0.029}
    assert bounds == pytest.approx(want_bounds, rel=1.0e-15)
    assert bounds["A1+B2"] == net.limit
    assert min(v for k, v in bounds.items() if k != "A1+B2") - net.limit > 0.018
    assert net.bordering_bound() == pytest.approx(0.029, rel=1.0e-15)
    assert net.d - net.s < 0.0
    assert net.a1 <= net.a2
    assert net.b2 + net.d <= net.b1
    assert abs(net.head(net.limit * (1.0 - 1.0e-9)) - net.open_head()) < 1.0e-6
    assert net.b2_drop(0.0) > 4.0 * el.STATE_MARGIN
    assert net.b2_drop(net.limit) > 8.0
    assert net.path_a_flow(0.0) > 0.0
    for q in (0.0, 0.5 * net.limit, 0.96 * net.limit):
        assert net.state_problem(q) is None, q

    floor = lb.FloorMirror()
    assert abs(floor.head(floor.d * (1.0 + 1.0e-9)) - floor.open_head()) < 1.0e-6
    assert floor.open_head() == lb.FM_H_R2 - lb.FM_H_R1 + floor.pump_lines(floor.d)

    bounded = lb.BoundedBelow()
    assert bounded.floor == bounded.limit == bounded.q0
    assert bounded.closure_floor() == pytest.approx(bounded.q0 - bounded.c, rel=1.0e-15)
    v = bounded.q0 / dv.area(dl.BORE)
    assert bounded.setting_head() == pytest.approx(
        0.0 + bounded.p_vp / (dl.RHO * dv.G) + v * v / (2.0 * dv.G), rel=1.0e-15
    )
    gap = bounded.kept_head() - bounded.low_head()
    want = bounded.setting_head() + lb.BB_PRV_IN.head_loss(bounded.q0, dl.NU) - lb.BB_H_R1
    assert gap == pytest.approx(want, rel=1.0e-12)

    for flow, head in (
        (net.limit, net.open_head() - 1.0),
        (floor.d, floor.open_head() + 10.0),
        (bounded.q0, bounded.low_head() - 1.0),
    ):
        curve = dl.pin_curve(flow, head)
        for q in np.linspace(0.0, 1.5 * flow, 13):
            assert abs(el.pump_head(curve, 1.0, float(q)) - dl.pin_head(flow, head, q)) < 1.0e-9
