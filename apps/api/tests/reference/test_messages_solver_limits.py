"""The words of slice D of the solver limits, through the public API (docs/proposals/
solver-limits.md §3 D2 and D7; CLAUDE.md D6, D7, D9, D10; METHOD_VERSION 1.6.7's branch).

Written from the proposal, the models and the contract by a tester who did not read
``services/``. Every case posts ``POST /api/v1/solve`` through FastAPI's TestClient
(``test_messages_a2.Api``, its client addresses) and checks the response against the closed forms
of ``derivations_messages_solver_limits`` (the suite's own laws), never solver code. D6: heads
within 0.5 % or 0.01 m, whichever is looser; flows within 0.5 % or Qtol (10⁻⁸ m³/s); a number a
message quotes, within D6 of its closed form.

**D7** (the contract: a pump dead-headed behind a valve its rule closed is not told that flow
would reverse and its check holds it, nor, with both sides closed off, that the system head
exceeds its shutoff head. One side: "its discharge is closed off, so it runs dead-headed at its
shutoff head (32 m at speed 1) and is held at no flow"; both: "both its sides are closed off, so
it is held at no flow (its shutoff head: …)". Code, severity and details unchanged). The
proposal's layout D, a pump behind a PRV set to 5 m against a 10 m tank, and its foot-valve
variant.

**D2** (the contract: a solve stopped at Maximum iterations while an active PRV's lagged velocity
head still closes its gap slowly and steadily, ratios 0.95 to 0.99 far from the root, says the
solve was still converging and names Maximum iterations, not "keep returning to this state";
values unchanged). Two PRVs in series on 0.3 m spools, at Maximum iterations 100 and 1000.

Values. The changes alter words only. The values these networks solve to are stated by closed
form and asserted (D7): zero flow in every connection; exactly the ports outside the closed-off
sections with heads, each at its reservoir's head, and none inside (SDD §4.10); the PRV and the
foot valve closed (reported closed, or without a result and named by ``ISOLATED_SECTION``); the
pump's status and operating head; the flag's details. D2: both PRVs active, the flow and every
port EGL at 1000. A not-converged solve has no values (``converged`` false), and iteration counts
have no closed form; they are left to the corpus comparison (TSD §10.4).

Measured before slice D (2026-12-15, HEAD ab53bc9, METHOD_VERSION 1.6.6, ``services/``
unchanged in the working tree): the two D7 tests and the D2 test at 100 fail on their words
("…dead-headed at its shutoff head (32 m at speed 1); flow would reverse, and the pump's check
holds it at zero"; "the system head exceeds its shutoff head (32 m at speed 1); it is held at no
flow, and both its sides are closed off"; "the status and branch-loss updates keep returning to
this state (control valves: V1)"), every value assertion before them passing; the D2 case at 1000
passes, as it must (no value changes).
"""

import math
from typing import Any

import pytest

from tests.reference import derivations_messages_a2 as dm
from tests.reference import derivations_messages_solver_limits as sl
from tests.reference import element_laws as el
from tests.reference.test_messages_a2 import (
    Api,
    assert_details,
    assert_no_flow,
    assert_still_converging,
    flags,
    flow_ok,
    head_ok,
    not_converged_message,
    quotes,
    reversal,
)

FALSE_CLAIMS = ("would reverse", "check holds", "exceeds its shutoff head")
"""Words of 1.6.6's PUMP_FLOW_REVERSAL that are false for a pump dead-headed behind a PRV its rule
closed (proposal §3 D7): nothing reverses, the PRV and not the pump's check holds the flow at
zero, and the head across the pump with the PRV open would be 8 m, below its 32 m shutoff."""


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


def assert_no_false_claim(message: str) -> None:
    for words in FALSE_CLAIMS:
        assert words not in message, (words, message)


def assert_prv_closed_by_its_rule(line: sl.DeadHeadPrvLine) -> None:
    """V's rule keeps it closed and no other state (the derivation's 1.–3., prvstatus in EGL
    form): closed at zero flow with its outlet at R2's 10 m, its inlet at the level H_R1 + S =
    34 m the re-test reads or at any other head; active, no forward flow (the residual h_set −
    (H_R2 + h_D2) is −5 m at Q = 0 and falls with Q) and a reverse flow Q₁ that closes it; open,
    its outlet at or above h_set + 5 m, which turns it active."""
    shutoff = dm.shutoff(dm.FALLING, 1.0)
    h_set = line.held_head(0.0)
    assert h_set == pytest.approx(sl.SET_HEAD, rel=1.0e-12)
    valve = line.valve()
    for h_in in (dm.H_R1 + shutoff, 0.0, h_set, sl.H_R2_DEAD, 1.0e3):
        assert (
            el.valve_move(valve, "closed", 0.0, h_in, sl.H_R2_DEAD, sl.RHO, el.HTOL, sl.D, sl.D)
            is None
        )
    assert (
        el.valve_state_problem(
            valve,
            "closed",
            0.0,
            dm.H_R1 + shutoff,
            sl.H_R2_DEAD,
            sl.RHO,
            el.STATE_MARGIN,
            sl.D,
            sl.D,
        )
        is None
    )
    assert line.active_residual(0.0) <= -(sl.H_R2_DEAD - sl.SET_HEAD) + 1.0e-12
    assert line.active_residual(0.01) < line.active_residual(0.0)
    q1 = line.first_flow()
    assert q1 < -el.QTOL
    any_head = math.nan  # the reverse-flow rule (lines 274, 280) reads no head
    assert (
        el.valve_move(valve, "active", q1, any_head, any_head, sl.RHO, el.HTOL, sl.D, sl.D)
        == "closed"
    )
    q_open = 0.01  # any forward flow the pump could deliver with V open
    h_out = sl.H_R2_DEAD + line.discharge.head_loss(q_open, sl.NU)
    assert h_out - line.held_head(q_open) >= sl.H_R2_DEAD - sl.SET_HEAD
    assert (
        el.valve_move(valve, "open", q_open, h_out, h_out, sl.RHO, el.HTOL, sl.D, sl.D) == "active"
    )


def assert_pump_closes_in_the_first_state(line: sl.DeadHeadPrvLine) -> None:
    """With V active (the initial state) the flow is Q₁ < 0 and PU's lift H(Q₁) on its start
    tangent clears S by more than STATE_MARGIN: pumpstatus closes it (``pump_move``); the
    static rise H_R2 − H_R1 = 8 m is below S, so with V open it would deliver forward."""
    curve, shutoff = dm.curve(dm.FALLING), dm.shutoff(dm.FALLING, 1.0)
    assert shutoff == 32.0  # the first point's head (the PCHIP passes through it)
    q1, lift = line.first_flow(), line.first_lift()
    assert lift - shutoff >= el.STATE_MARGIN
    assert el.pump_move("on", curve, 1.0, "running", q1, lift, el.HTOL) == "no_flow"
    assert shutoff - dm.static_rise(sl.H_R2_DEAD) >= el.STATE_MARGIN


def assert_closed_off(
    state: dict[str, Any], heads: dict[str, float], closed_valves: tuple[str, ...]
) -> None:
    """Exactly these ports have heads, each within D6 (the rest lie in a section closed off from
    every fixed-pressure boundary, which has no head, SDD §4.10); each closed valve is reported
    closed at zero flow or, with a port in such a section, has no result and an
    ``ISOLATED_SECTION`` flag names it (as ``test_reference_cases.py`` reads it)."""
    nodes = state["nodeResults"]
    assert set(nodes) == set(heads), sorted(nodes)
    for port, head in heads.items():
        assert head_ok(nodes[port]["egl"], head), (port, nodes[port]["egl"], head)
    isolated = {
        cid
        for flag in flags(state, "ISOLATED_SECTION")
        for cid in str(flag["details"].get("componentIds", "")).split(", ")
    }
    for cid in closed_valves:
        result = state["valveResults"].get(cid)
        if result is None:
            assert cid in isolated, (cid, isolated)
        else:
            assert (result["state"], result["flow"]) == ("closed", 0.0), (cid, result)


# --------------------------------------------------------------------------- D7


def test_a_pump_behind_a_prv_its_rule_closes_runs_dead_headed_without_a_reversal_claim(
    api: Api,
) -> None:
    """Layout D: V is closed by its own rule, PU dead-headed on its discharge (TSD §5.4): no flow
    in any link, PU at no flow with operatingHead S = 32 m; R1 and PU's suction at 2 m, V's
    outlet and R2 at 10 m, PU's discharge and V's inlet closed off without a head, V closed. Its
    PUMP_FLOW_REVERSAL keeps headRise = shutoffHead = 32 m with closedOff 'discharge', and its
    message says it runs dead-headed at its shutoff head and is held at no flow, never that flow
    would reverse and its check holds it (D7)."""
    line = sl.DeadHeadPrvLine()
    assert_prv_closed_by_its_rule(line)
    assert_pump_closes_in_the_first_state(line)
    shutoff = dm.shutoff(dm.FALLING, 1.0)
    state = api.solve(line.project())
    assert_no_flow(state, shutoff)
    heads = {
        "R1:port_1": dm.H_R1,
        "PU:suction": dm.H_R1,
        "V:outlet": sl.H_R2_DEAD,
        "R2:port_1": sl.H_R2_DEAD,
    }
    assert_closed_off(state, heads, ("V",))
    flag = reversal(state)
    assert_details(
        flag["details"], {"headRise": shutoff, "shutoffHead": shutoff, "closedOff": "discharge"}
    )
    message: str = flag["message"]
    assert "its discharge is closed off, so it runs dead-headed at its shutoff head" in message
    assert f"its shutoff head ({shutoff:g} m at speed 1) and is held at no flow" in message
    assert quotes(message, shutoff, head_ok)
    assert_no_false_claim(message)


def test_a_pump_with_a_foot_valve_behind_a_prv_its_rule_closes_says_both_sides(api: Api) -> None:
    """The foot-valve variant: CF and V closed (CF on Q₁'s reverse flow, V by its rule), every
    link at zero flow, R1 and CF's inlet at 2 m, V's outlet and R2 at 10 m, the ports between CF
    and V closed off without a head; PU has no result (both its sides closed off, TSD §5.4) and
    its flag keeps shutoffHead 32 m with closedOff 'both'. Its message says both its sides are
    closed off, so it is held at no flow, with its shutoff head, and claims no reversal and no
    system head above the shutoff head (8 m with V open, D7)."""
    line = sl.DeadHeadPrvLine(foot_valve=True)
    assert_prv_closed_by_its_rule(line)
    assert_pump_closes_in_the_first_state(line)
    q1 = line.first_flow()
    assert el.one_way_move("open", q1, 0.0, el.HTOL) == "closed"  # CF on the reverse flow
    shutoff = dm.shutoff(dm.FALLING, 1.0)
    state = api.solve(line.project())
    assert state["converged"], state["convergence"]["message"]
    assert "PU" not in state["pumpResults"]
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())
    heads = {
        "R1:port_1": dm.H_R1,
        "CF:inlet": dm.H_R1,
        "V:outlet": sl.H_R2_DEAD,
        "R2:port_1": sl.H_R2_DEAD,
    }
    assert_closed_off(state, heads, ("CF", "V"))
    assert [f["componentId"] for f in flags(state, "CHECK_VALVE_CLOSED")] == ["CF"]
    flag = reversal(state)
    assert_details(flag["details"], {"shutoffHead": shutoff, "closedOff": "both"})
    message: str = flag["message"]
    assert "both its sides are closed off, so it is held at no flow" in message
    assert f"(its shutoff head: {shutoff:g} m at speed 1)" in message
    assert quotes(message, shutoff, head_ok)
    assert_no_false_claim(message)


# --------------------------------------------------------------------------- D2


def series_flow(series: sl.PrvSeries) -> float:
    """The closed-form flow, both PRVs active there by prvstatus, on V2's slow spool (r between
    1 and 1.2, TSD §12 item 5); V2, L3 and R2 are CS-3's 0.3 m spool, so its flow is that one's."""
    q = series.flow()
    assert series.active_problems(q) == []
    assert 1.0 < series.contraction_ratio(q) < 1.2
    assert q == pytest.approx(dm.PrvSpool(series.length).spool_flow(), rel=1.0e-12)
    return q


def test_two_prvs_in_series_at_100_iterations_say_still_converging(api: Api) -> None:
    """At Maximum iterations 100 the solve stops with the active PRVs' lag still closing the gap
    (the proposal measured a ratio of 0.955 in every iteration, converging from that start in
    373): not converged (unchanged), and the message, which the NOT_CONVERGED flag carries,
    says the solve was still converging, names Maximum iterations and suggests raising it, and
    never says the updates keep returning to this state (D2)."""
    assert dm.DEFAULT_MAX_ITERATIONS == 100
    series = sl.PrvSeries(max_iterations=100)
    series_flow(series)
    message = not_converged_message(api.solve(series.project()))
    assert_still_converging(message, at_the_largest=False)


def test_two_prvs_in_series_at_1000_iterations_converge_both_active(api: Api) -> None:
    """At Maximum iterations 1000: converged, V1 and V2 active, every line at the root of
    h_set2(Q) − h_L3(Q) = H_R2; V1's inlet H_R1 − h_L1(Q), its outlet h_set1(Q), V2's inlet
    h_set1(Q) − h_L2(Q), its outlet h_set2(Q), R2's head 5 m; no NOT_CONVERGED flag."""
    series = sl.PrvSeries(max_iterations=1000)
    q = series_flow(series)
    state = api.solve(series.project())
    assert state["converged"], state["convergence"]["message"]
    for cid in ("V1", "V2"):
        assert state["valveResults"][cid]["state"] == "active", cid
    for cid in ("L1", "L2", "L3"):
        assert flow_ok(state["linkResults"][cid]["flow"], q), (cid, q)
    nodes: dict[str, Any] = state["nodeResults"]
    for port, head in series.heads(q).items():
        assert head_ok(nodes[port]["egl"], head), (port, nodes[port]["egl"], head)
    assert not flags(state, "NOT_CONVERGED")
