"""Every element obeys its own status rule at the answer, beyond a Crane tee leg too, through the
public API (loose ends C, item I; CLAUDE.md D6, D9: EPANET 2.2's rules on the EGL; TSD §5.4
*Closed-off sections* and *Branches*; METHOD_VERSION 1.6.5).

Written from the decisions, the models and the contract by a tester who did not read
``services/``. The closed forms are ``derivations_dead_tee_leg``'s (the suite's own laws, the
pump flow by ``brentq``); the case file ``prv_open_beyond_crane_tee`` is also run by
``test_reference_cases.py`` with every value D6 checks there. This module adds what item I is
about, at the solver's **own reported** state: no section is closed off (no ISOLATED_SECTION),
PR5 has a result and is open, and each element's rule holds exactly (margin −Htol) at the flows
and port EGLs the solve reports (``TeeLine.rule_problems``). Two networks of one shape (a pump
into a Crane tee; the branch through an ideal PRV to a tank below its setting, the run through
an active FCV): the case (R7 50 m, PRV 550 kPa(g), the pump inside its curve's data) and network
A exactly as reported (R7 25 m, PRV 290,685.36 Pa(g)), whose pump runs beyond its curve's last
point, so that solve also carries PUMP_OUTSIDE_CURVE on PU1. In both the closed state the defect
reported is ruled out by PR5's own rule at either zero-flow reading of T3's dead branch, and an
active state by its outlet line (self-checks below).

D6: heads within 0.5 % or 0.01 m, flows within 0.5 % or Qtol (10⁻⁸ m³/s).

Measured on 1.6.4 (``/dev/shm/c-before``, ``git archive d460e06``, these files on PYTHONPATH):
2 of the 4 tests fail, both API cases (PR5 closed off: 'ISOLATED_SECTION ... closed off: PR5,
T3', the pump at the FCV's 0.01 m³/s); the 2 self-checks pass. On the working tree of
2026-12-02 (the solver change in progress) all 4 pass.
"""

import itertools
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.project import Project
from tests.reference import derivations_dead_tee_leg as dt
from tests.reference import element_laws as el

SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
FCV_FLOW_TOLERANCE = el.QTOL / 0.01
"""Relative: an active FCV's reported flow may differ from its 0.01 m³/s setpoint by Qtol."""

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.98.0.0/16), changed every 40
    requests (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.98.{n // 256 % 256}.{n % 256}", 50000))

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


NETWORKS = [
    pytest.param(dt.TeeLine(), False, id="inside-the-curve"),
    pytest.param(dt.NETWORK_A, True, id="network-A-as-reported"),
]


@pytest.mark.parametrize(("net", "beyond_curve"), NETWORKS)
def test_the_closed_form_keeps_every_rule_and_rules_out_the_others(
    net: dt.TeeLine, beyond_curve: bool
) -> None:
    """Self-check: at the closed-form answer every element keeps its rule by STATE_MARGIN; the
    pump is inside its curve's data in the case and beyond it in network A; PR5 closed fails
    its rule at both zero-flow readings of the dead branch, and no flow holds it active."""
    q = net.pump_flow()
    assert net.rule_problems(q, net.heads(q)) == []
    assert el.pump_in_curve_range(dt.curve(), 1.0, q) is not beyond_curve
    assert el.crane_step_distance((q - net.fcv_setpoint) / q) > dt.STEP_MARGIN
    assert all(problem is not None for problem in net.closed_prv_problems())
    assert min(net.dead_branch_heads()) - net.held_head(0.0) > el.STATE_MARGIN
    assert net.active_prv_excess() < -el.STATE_MARGIN


@pytest.mark.parametrize(("net", "beyond_curve"), NETWORKS)
def test_every_element_obeys_its_own_rule_at_the_reported_state(
    api: Api, net: dt.TeeLine, beyond_curve: bool
) -> None:
    """Converged, nothing closed off, PR5 open with a result, FC9 active, PU1 running; flows and
    port EGLs within D6 of the closed form; and at the reported flows and EGLs each element's
    rule holds exactly (margin −Htol): what item I requires of the answer."""
    q = net.pump_flow()
    want = net.heads(q)
    state = api.solve(net.project())
    assert state["converged"], state["convergence"]["message"]
    codes = [f["code"] for f in state["flags"]]
    assert "ISOLATED_SECTION" not in codes, state["flags"]
    assert ("PUMP_OUTSIDE_CURVE" in codes) is beyond_curve
    assert state["valveResults"]["PR5"]["state"] == "open"
    assert state["valveResults"]["FC9"]["state"] == "active"
    assert state["pumpResults"]["PU1"]["status"] == "running"
    links = state["linkResults"]
    q_f = net.fcv_setpoint
    for cid, flow in (("L2", q), ("L4", q), ("L6", q - q_f), ("L8", q - q_f), ("L10", q_f)):
        assert flow_ok(links[cid]["flow"], flow), (cid, links[cid]["flow"], flow)
    nodes = state["nodeResults"]
    for key, egl in want.items():
        assert head_ok(nodes[key]["egl"], egl), (key, nodes[key]["egl"], egl)
    reported = {key: nodes[key]["egl"] for key in want}
    problems = net.rule_problems(
        links["L4"]["flow"],
        reported,
        margin=-el.HTOL,
        q_fcv=links["L10"]["flow"],
        q_rel_tol=FCV_FLOW_TOLERANCE,
    )
    assert problems == [], problems
