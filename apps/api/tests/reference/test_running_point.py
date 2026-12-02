"""A fixed-speed pump with no state under EPANET 2.2's rule runs at its running point, through
the public API (loose ends C, item II; CLAUDE.md D6, D9 as decided for METHOD_VERSION 1.6.5;
TSD §5.4 *Pumps*).

Written from the decisions, the models and the contract by a tester who did not read
``services/``. Every case posts ``POST /api/v1/solve`` through FastAPI's TestClient and checks the
response against the closed forms of ``derivations_running_point`` (the suite's own laws, roots
by ``brentq``), never solver code. D6: heads within 0.5 % or 0.01 m, whichever is looser; flows
within 0.5 % or Qtol (10⁻⁸ m³/s).

**The change** (CLAUDE.md D9, a deliberate departure from EPANET 2.2 decided for 1.6.5): a
fixed-speed pump whose rule has no consistent state (open, the head across it at its running
point exceeds its shutoff head s²H₀(0) but stays within the curve's highest point; closed, the
head across it at zero flow is at or below s²H₀(0)) is reported running at its running point.
The line R1 (2 m) → 10 m → PU → 20 m → R2 on six curve shapes that rise above their 30 m
shutoff head: the drooping curve at R2 31.5, 31.0 and 32.0 m, flat_top, rise_level, rising and
two_maxima at 31.5 m (static rise shutoff − 0.5 m) and 32.0 m (at the shutoff head). Each has
one stable forward root within its highest point (self-checked); droop_then_rise is left out
(two stable forward roots, ``derivations_running_point``). Asserted: converged, PU running at
the root's flow and head, both lines' flows, the four port EGLs, and neither NOT_CONVERGED nor
PUMP_FLOW_REVERSAL (the pump runs forward). Other flags are not pinned: the contract does not
fix whether such a point carries one.

**What must not change.** (i) A static rise above the shutoff head and within the curve's
highest point (CS-2's band, R2 32.3 m on every shape): held at no flow, operatingHead the static
rise, PUMP_FLOW_REVERSAL with CS-2's words "but not its curve's peak" and peakHead the highest
point. (ii) A running point above the curve's highest point (the rising curve on a short line,
5 m and 5 m, R2 31.5 m: one root at 0.0764 m³/s, 37.6 m, on the end tangent above 33 m): not
converged, naming PU. (iii) Speed-controlled pumps keep EPANET 2.2's rule: ``test_messages_a2``
(the band at maximum speed, status cycling at minimum speed) is unchanged.

Measured on 1.6.4 (``/dev/shm/c-before``, ``git archive d460e06``, these files on PYTHONPATH):
11 of the 36 tests fail, every API case of the change (each 'statuses oscillate between states
already solved (components: PU)', not converged); the 25 that pass there are the self-checks of
the closed forms (19) and the negatives (6: five band cases and the end-tangent case). On the
working tree of 2026-12-02 (the solver change in progress) all 36 pass.
"""

import itertools
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.project import Project
from tests.reference import derivations_messages_a2 as dm
from tests.reference import derivations_running_point as rp
from tests.reference import element_laws as el

SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
PEAK_MARKER = "but not its curve's peak"

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.97.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.97.{n // 256 % 256}.{n % 256}", 50000))

    def solve(self, project: Project) -> dict[str, Any]:
        if self._sent == 40:
            self._client, self._sent = self._new(), 0
        self._sent += 1
        body = {
            "project": project.model_dump(mode="json", by_alias=True, exclude_none=True),
            "options": {"includeSystemCurve": False},
        }
        response: httpx.Response = self._client.post(SOLVE, json=body)
        assert response.status_code == 200, f"{response.status_code} {response.text[:2000]}"
        state: dict[str, Any] = response.json()["solvedState"]
        return state


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


def head_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), HEAD_FLOOR)


def flow_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), FLOW_FLOOR)


def codes(state: dict[str, Any]) -> list[str]:
    return [f["code"] for f in state["flags"]]


RUNNING_CASES = [
    pytest.param("drooping", rp.SHUTOFF_LESS_HALF, id="drooping-31.5"),
    pytest.param("drooping", 31.0, id="drooping-31.0"),
    pytest.param("drooping", rp.AT_SHUTOFF, id="drooping-32.0"),
    *(
        pytest.param(shape, h2, id=f"{shape}-{h2}")
        for shape in ("flat_top", "rise_level", "rising", "two_maxima")
        for h2 in (rp.SHUTOFF_LESS_HALF, rp.AT_SHUTOFF)
    ),
]


# --------------------------------------------------------------------------- self-checks


@pytest.mark.parametrize("shape", list(rp.SHAPES))
def test_the_pchip_highest_value_is_the_highest_data_point(shape: str) -> None:
    """The suite's PCHIP law sampled densely over the data never exceeds the largest data head
    and reaches it (Fritsch–Carlson monotonicity between data points), and every shape rises
    above its 30 m shutoff head."""
    points = rp.SHAPES[shape]
    top = rp.highest_head(points, 1.0)
    assert rp.highest_by_sampling(points, 1.0) == pytest.approx(top, abs=1.0e-9)
    assert rp.highest_by_sampling(points, 1.0) <= top * (1.0 + 1.0e-12)
    assert dm.shutoff(points, 1.0) == 30.0
    assert top > 30.0


@pytest.mark.parametrize(("shape", "h2"), RUNNING_CASES)
def test_the_running_point_is_the_only_stable_forward_root(shape: str, h2: float) -> None:
    """Item II's conditions hold on the closed form: the static rise at or below the shutoff
    head (closed, the rule re-opens it), exactly one forward root, stable (the pump's slope
    below the system's), its head above the shutoff head (open, the rule closes it) and within
    the curve's highest point."""
    pl = rp.line(shape, h2)
    roots = rp.forward_roots(pl)
    assert len(roots) == 1, roots
    point = rp.rule_ii_point(pl)
    assert point == roots[0]
    assert point.pump_slope < point.system_slope
    shutoff = dm.shutoff(pl.points, 1.0)
    assert dm.static_rise(h2) <= shutoff
    assert point.head - shutoff > el.HTOL
    assert point.head <= rp.highest_head(pl.points, 1.0) * (1.0 + 1.0e-12)
    assert point.head == pytest.approx(rp.system_head(pl, point.flow), abs=1.0e-9)
    assert el.pump_in_curve_range(dm.curve(pl.points), 1.0, point.flow)


@pytest.mark.parametrize("h2", [rp.SHUTOFF_LESS_HALF, rp.AT_SHUTOFF])
def test_droop_then_rise_has_two_stable_forward_roots(h2: float) -> None:
    """Why droop_then_rise is left out: besides its root on the falling stretch it has an
    unstable root near its last point and a stable one far out on its rising end tangent
    (about 0.19 m³/s and 176 m), so a solve may reach either; no single answer is expected."""
    roots = rp.forward_roots(rp.line("droop_then_rise", h2))
    assert [r.stable for r in roots] == [True, False, True]
    assert roots[2].flow > 6.0 * 0.03
    assert roots[2].head > rp.highest_head(rp.SHAPES["droop_then_rise"], 1.0)
    with pytest.raises(ValueError, match="2 stable forward roots"):
        rp.rule_ii_point(rp.line("droop_then_rise", h2))


# --------------------------------------------------------------------------- the change


@pytest.mark.parametrize(("shape", "h2"), RUNNING_CASES)
def test_a_pump_with_no_consistent_state_runs_at_its_running_point(
    api: Api, shape: str, h2: float
) -> None:
    """Converged, PU running at the closed-form root Q* with head H(Q*) = H_sys(Q*); both lines
    carry Q*; PU:suction at H_R1 − h_L1(Q*), PU:discharge at h2 + h_L2(Q*)."""
    pl = rp.line(shape, h2)
    point = rp.rule_ii_point(pl)
    state = api.solve(pl.project())
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running"
    assert flow_ok(pu["operatingFlow"], point.flow), (pu["operatingFlow"], point.flow)
    assert head_ok(pu["operatingHead"], point.head), (pu["operatingHead"], point.head)
    for cid in ("L1", "L2"):
        assert flow_ok(state["linkResults"][cid]["flow"], point.flow), cid
    for key, want in rp.port_heads(pl, point.flow).items():
        assert head_ok(state["nodeResults"][key]["egl"], want), (key, want)
    assert "NOT_CONVERGED" not in codes(state)
    assert "PUMP_FLOW_REVERSAL" not in codes(state)


# --------------------------------------------------------------------------- unchanged


@pytest.mark.parametrize("shape", [s for s in rp.SHAPES if s != "drooping"])
def test_a_static_rise_in_the_band_keeps_no_flow(api: Api, shape: str) -> None:
    """(i) CS-2's band on the other shapes (the drooping curve's is ``test_messages_a2``'s): the
    static rise 30.3 m exceeds the 30 m shutoff head and lies within the highest point, so the
    closed state holds by EPANET 2.2's rule (``band_problem``): no flow, every link at zero,
    operatingHead the static rise, and PUMP_FLOW_REVERSAL with CS-2's words and peakHead the
    highest point (its flow is not pinned: on flat_top, rise_level and two_maxima two data points
    share the highest head)."""
    pl = rp.line(shape, rp.IN_BAND)
    assert rp.band_problem(pl) is None
    rise, top = dm.static_rise(rp.IN_BAND), rp.highest_head(pl.points, 1.0)
    state = api.solve(pl.project())
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "no_flow"
    assert pu["operatingFlow"] == 0.0
    assert head_ok(pu["operatingHead"], rise)
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())
    [flag] = [f for f in state["flags"] if f["code"] == "PUMP_FLOW_REVERSAL"]
    assert flag["componentId"] == "PU"
    assert PEAK_MARKER in flag["message"]
    assert head_ok(flag["details"]["peakHead"], top)
    assert head_ok(flag["details"]["headRise"], rise)


def test_a_running_point_above_the_highest_point_is_not_converged(api: Api) -> None:
    """(ii) The rising curve (its end tangent rises) on a short line, 5 m and 5 m, at R2 31.5
    m: closed, the rule re-opens it (static rise 29.5 m); its one forward root, stable, lies on
    the end tangent at 0.0764 m³/s and 37.6 m, above the 33 m highest point, so item II does not
    apply and the solve stays not converged, naming PU."""
    pl = rp.line("rising", rp.SHUTOFF_LESS_HALF, l1=5.0, l2=5.0)
    point = rp.above_top_point(pl)
    assert point.head - rp.highest_head(pl.points, 1.0) > 4.0
    state = api.solve(pl.project())
    assert not state["converged"]
    assert "PU" in state["convergence"]["message"]
    assert "NOT_CONVERGED" in codes(state)
