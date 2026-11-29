"""Messages that point the right way, through the public API (docs/proposals/loose-ends.md §3
CS-1, CS-2 and CS-3; §9 B2: EPANET 2.2's closing rule stays, its words are fixed; CLAUDE.md D6,
D9, D10, D11; METHOD_VERSION 1.6.3).

Written from the proposal, the models and the contract by a tester who did not read
``services/``. Every case posts ``POST /api/v1/solve`` through FastAPI's TestClient and checks
the response against the closed forms of ``derivations_messages_a2`` (the suite's own laws), never
solver code. D6: heads within 0.5 % or 0.01 m, whichever is looser; flows within 0.5 % or Qtol
(10⁻⁸ m³/s); a number a message or a flag's details quote, within D6 of its closed form.

**CS-1** (the contract: ``PUMP_FLOW_REVERSAL``'s details gain ``closedOff``, the side its message
names, 'suction' or 'discharge' where the pump runs dead-headed and 'both' where both sides are
closed off, absent where the head across exceeds the shutoff head with both sides' heads known;
every other detail as before). The foot-valve network of CS-1's example, the same check valve on
the discharge side, both, and none.

**CS-2** (the contract: where a pump is held at no flow by a head across it above its shutoff
head but not above its drooping curve's peak at its speed, the message says "but not its curve's
peak", gives the peak's head and flow, and no longer says "flow would reverse"; details gain
``peakHead`` and ``peakFlow``, s² × and s × the highest point's head and flow; above the peak, or
on a curve that does not droop, message and details as before). Fixed speed 1 and 0.9, and a
speed-controlled pump at its maximum speed 0.9.

**CS-3** (the contract: where the outer loop keeps returning to a state whose inner solve failed
only by reaching Maximum iterations while still converging steadily, the message says "still
converging" and names "Maximum iterations", suggests raising it (or, at the schema's largest,
says so), and not "keep returning to this state"; the ``NOT_CONVERGED`` flag carries the same
message; values and convergence unchanged). CS-3's PRV spool network at 0.3, 1 and 5 m, at 100
and 1000 iterations; spools of 0.1, 0.13 and 0.05 m from a higher R1 (so V stays active), whose
largest flow change falls in every iteration but more slowly (about 1/r, r 1.008 to 1.022, TSD §12
item 5), at the default limit and at the schema's largest, 1000; and status cycling (a
speed-controlled pump at minimum speed in its drooping band), where the rule must not fire.

Values. The changes alter words and flag details only. The values these networks solve to are
stated here by closed form wherever one exists, and asserted: every pump case's flows (0 in every
connection), statuses, operating heads and the port EGLs the solve reports; the converged spools'
flows and the PRV's state. Not-converged solves have no values (``converged`` false, as before),
and iteration counts have no closed form, so they are left to the corpus comparison (TSD §10.4).

Measured on 1.6.3 before A2 (HEAD f09b252, ``git archive`` into a scratch copy with these two
files): 11 of the 21 tests fail, every one that reads a new detail or new words; the 10 that pass
there (the unchanged no-side and above-peak cases, the self-check, the converged spools and the
cycling negative) check what must not change. On the A2 build (2026-11-29, solver files last
changed 04:28 UTC): 19 pass; the two that fail are spools whose largest flow change falls in
every iteration by about 1/r = 0.983 and 0.992 (measured 0.98 and 0.992, run by run at limits
89 to 100 and 985 to 1000), which the build's rule does not call still converging (it did at
0.979 and faster).
"""

import itertools
import re
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.project import Project
from tests.reference import derivations_messages_a2 as dm
from tests.reference import element_laws as el

SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s

PEAK_MARKER = "but not its curve's peak"
REVERSE = "flow would reverse"
STILL = "still converging"
MAX_ITERATIONS = "Maximum iterations"
CYCLING = "keep returning to this state"
NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.95.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.95.{n // 256 % 256}.{n % 256}", 50000))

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


def flags(state: dict[str, Any], code: str) -> list[dict[str, Any]]:
    return [f for f in state["flags"] if f["code"] == code]


def reversal(state: dict[str, Any]) -> dict[str, Any]:
    """The one PUMP_FLOW_REVERSAL flag, on PU."""
    found = flags(state, "PUMP_FLOW_REVERSAL")
    assert len(found) == 1, found
    assert found[0]["componentId"] == "PU"
    assert found[0]["severity"] == "invalid"
    return found[0]


def quotes(message: str, value: float, ok: Any) -> bool:
    """Whether the message quotes a number within ``ok``'s tolerance of value."""
    return any(ok(float(n), value) for n in NUMBER.findall(message))


def assert_details(details: dict[str, Any], want: dict[str, float | str]) -> None:
    """Exactly these keys; heads by D6, flows (key ending in Flow) by D6's flow rule, words
    exactly."""
    assert set(details) == set(want), details
    for key, value in want.items():
        if isinstance(value, str):
            assert details[key] == value, (key, details[key])
        elif key.endswith("Flow"):
            assert flow_ok(details[key], value), (key, details[key], value)
        else:
            assert head_ok(details[key], value), (key, details[key], value)


def assert_no_flow(state: dict[str, Any], operating_head: float, speed: float = 1.0) -> None:
    """Converged, PU at no flow with this EGL rise, every connection at Q = 0 (zero flow)."""
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "no_flow"
    assert pu["operatingFlow"] == 0.0
    assert head_ok(pu["operatingHead"], operating_head), pu["operatingHead"]
    assert pu["speed"] == pytest.approx(speed, rel=1.0e-12)
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())


def assert_reservoir_heads(state: dict[str, Any], h2: float) -> None:
    eglr = state["nodeResults"]
    assert head_ok(eglr["R1:port_1"]["egl"], dm.H_R1)
    assert head_ok(eglr["R2:port_1"]["egl"], h2)


def today_reversal(rise: float, shutoff: float, speed: float) -> str:
    """The message a pump held at no flow by a head above its shutoff head gets before A2,
    which the contract keeps wherever no side is closed off and the band does not apply."""
    return (
        f"pump 'PU': the system head across it ({rise:g} m) exceeds its shutoff head "
        f"({shutoff:g} m at speed {speed:g}); {REVERSE}, and the pump's check holds it at zero"
    )


# --------------------------------------------------------------------------- CS-1


def test_foot_valve_dead_head_names_the_suction(api: Api) -> None:
    """CS-1's example: the foot valve CV closes, PU runs dead-headed at s²H₀(0) = 32 m, its
    discharge EGL at R2's 40 m. closedOff 'suction', the side the message names."""
    shutoff = dm.shutoff(dm.FALLING, 1.0)
    assert shutoff == 32.0  # the first point's head (PCHIP passes through it)
    assert dm.static_rise(40.0) - shutoff >= el.STATE_MARGIN  # held at no flow
    state = api.solve(dm.FootValveLine("suction").project())
    assert_no_flow(state, shutoff)
    assert head_ok(state["nodeResults"]["PU:discharge"]["egl"], 40.0)
    assert_reservoir_heads(state, 40.0)
    flag = reversal(state)
    words = "its suction is closed off, so it runs dead-headed at its shutoff head"
    assert words in flag["message"]
    assert_details(
        flag["details"], {"headRise": shutoff, "shutoffHead": shutoff, "closedOff": "suction"}
    )


def test_discharge_check_dead_head_names_the_discharge(api: Api) -> None:
    """The same check valve on PU's discharge, held shut by R2 (40 m above H_R1 + 32 = 34 m):
    PU's suction EGL is R1's 2 m, it runs dead-headed at 32 m. closedOff 'discharge'."""
    shutoff = dm.shutoff(dm.FALLING, 1.0)
    assert 40.0 - (dm.H_R1 + shutoff) >= el.STATE_MARGIN  # CV's inlet below its outlet
    state = api.solve(dm.FootValveLine("discharge").project())
    assert_no_flow(state, shutoff)
    assert head_ok(state["nodeResults"]["PU:suction"]["egl"], dm.H_R1)
    assert_reservoir_heads(state, 40.0)
    flag = reversal(state)
    words = "its discharge is closed off, so it runs dead-headed at its shutoff head"
    assert words in flag["message"]
    assert_details(
        flag["details"], {"headRise": shutoff, "shutoffHead": shutoff, "closedOff": "discharge"}
    )


def test_both_sides_closed_off_say_both(api: Api) -> None:
    """A foot valve CF and a discharge check CV against 40 m: both shut, every link at zero
    flow, PU without a result; its flag keeps shutoffHead alone (no head across is known) and
    gains closedOff 'both'."""
    state = api.solve(dm.FootValveLine("both").project())
    assert state["converged"], state["convergence"]["message"]
    assert "PU" not in state["pumpResults"]
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())
    assert_reservoir_heads(state, 40.0)
    flag = reversal(state)
    assert "both its sides are closed off" in flag["message"]
    assert_details(
        flag["details"], {"shutoffHead": dm.shutoff(dm.FALLING, 1.0), "closedOff": "both"}
    )


def test_no_side_closed_off_has_no_closed_off_detail(api: Api) -> None:
    """No check valve: PU held at no flow with both sides open, headRise = H_R2 − H_R1 = 40 − 2
    = 38 m (zero flow: no line loses anything), above the 32 m shutoff; no closedOff, and on this
    curve (highest at shutoff, it does not droop) no peak: message and details as before."""
    assert not dm.droops(dm.FALLING)
    rise, shutoff = dm.static_rise(40.0), dm.shutoff(dm.FALLING, 1.0)
    assert rise == 38.0
    state = api.solve(dm.FootValveLine(None).project())
    assert_no_flow(state, rise)
    assert head_ok(state["nodeResults"]["PU:suction"]["egl"], dm.H_R1)
    assert head_ok(state["nodeResults"]["PU:discharge"]["egl"], 40.0)
    flag = reversal(state)
    assert_details(flag["details"], {"headRise": rise, "shutoffHead": shutoff})
    assert flag["message"] == today_reversal(rise, shutoff, 1.0)


# --------------------------------------------------------------------------- CS-2


@pytest.mark.parametrize("speed", [1.0, 0.9])
def test_the_drooping_curves_peak_is_its_highest_point_by_the_affinity_laws(speed: float) -> None:
    """Self-check of the closed form: the suite's PCHIP law sampled densely peaks at s × 0.01
    m³/s and s² × 31 m (affinity laws on the highest data point), and the falling curve has no
    peak above its shutoff."""
    flow, head = dm.curve_peak(dm.DROOPING, speed)
    assert (flow, head) == (speed * 0.01, speed * speed * 31.0)
    sampled_flow, sampled_head = dm.peak_by_sampling(dm.DROOPING, speed)
    assert sampled_head <= head * (1.0 + 1.0e-12)
    assert sampled_head == pytest.approx(head, abs=1.0e-6)
    assert sampled_flow == pytest.approx(flow, abs=2.0 * 1.2 * speed * 0.03 / 30000)
    assert dm.droops(dm.DROOPING)
    _, falling_head = dm.peak_by_sampling(dm.FALLING, speed)
    assert falling_head == pytest.approx(dm.shutoff(dm.FALLING, speed), rel=1.0e-12)


BAND_CASES = [
    pytest.param(1.0, 32.3, id="s1-30.3m"),  # CS-2's example: (30, 31]
    pytest.param(0.9, 26.7, id="s0.9-24.7m"),  # (24.3, 25.11]
]


def assert_band_flag(flag: dict[str, Any], rise: float, speed: float) -> None:
    shutoff = dm.shutoff(dm.DROOPING, speed)
    peak_flow, peak_head = dm.curve_peak(dm.DROOPING, speed)
    assert rise - shutoff >= 0.25  # well inside the band
    assert peak_head - rise >= 0.25
    message = flag["message"]
    assert PEAK_MARKER in message
    assert REVERSE not in message
    assert "shutoff" in message
    assert "check" in message
    assert quotes(message, peak_head, head_ok), (message, peak_head)
    assert quotes(message, peak_flow, flow_ok), (message, peak_flow)
    assert_details(
        flag["details"],
        {"headRise": rise, "shutoffHead": shutoff, "peakHead": peak_head, "peakFlow": peak_flow},
    )


@pytest.mark.parametrize(("speed", "h2"), BAND_CASES)
def test_drooping_band_says_not_above_the_peak(api: Api, speed: float, h2: float) -> None:
    """Held at no flow by a static rise above s²H₀(0) but not above s² × 31 m: the band words,
    peakHead s² × 31 m at peakFlow s × 0.01 m³/s; values: no flow, operatingHead = headRise =
    h2 − 2 m, each port at its reservoir's head."""
    rise = dm.static_rise(h2)
    state = api.solve(dm.PumpLine(dm.DROOPING, h2, speed=speed).project())
    assert_no_flow(state, rise, speed)
    assert head_ok(state["nodeResults"]["PU:suction"]["egl"], dm.H_R1)
    assert head_ok(state["nodeResults"]["PU:discharge"]["egl"], h2)
    assert_band_flag(reversal(state), rise, speed)


ABOVE_PEAK_CASES = [
    pytest.param(1.0, 33.6, id="s1-31.6m"),  # above 31 m
    pytest.param(0.9, 27.6, id="s0.9-25.6m"),  # above 25.11 m
    pytest.param(0.9, 32.3, id="s0.9-30.3m"),  # in the s = 1 band, above the s = 0.9 peak
]


@pytest.mark.parametrize(("speed", "h2"), ABOVE_PEAK_CASES)
def test_drooping_curve_above_its_peak_keeps_todays_words(
    api: Api, speed: float, h2: float
) -> None:
    """A static rise above the peak at the pump's speed: no running point, the message and
    details exactly as before A2 (flow would reverse; no peakHead)."""
    rise, shutoff = dm.static_rise(h2), dm.shutoff(dm.DROOPING, speed)
    _, peak_head = dm.curve_peak(dm.DROOPING, speed)
    assert rise - peak_head >= 0.3
    state = api.solve(dm.PumpLine(dm.DROOPING, h2, speed=speed).project())
    assert_no_flow(state, rise, speed)
    flag = reversal(state)
    assert_details(flag["details"], {"headRise": rise, "shutoffHead": shutoff})
    assert flag["message"] == today_reversal(rise, shutoff, speed)


def test_speed_controlled_pump_at_its_maximum_speed_gets_the_band_words(api: Api) -> None:
    """A flow setpoint (0.02 m³/s) the drive cannot reach: at its maximum speed 0.9 the curve's
    head at the setpoint lies below the static rise, so the drive is at 0.9, where PU closes as
    a fixed pump (TSD §5.4). The rise 24.7 m lies in the 0.9 band (24.3, 25.11], so its
    PUMP_FLOW_REVERSAL takes the band words at the speed reported."""
    h2, speed, setpoint = 26.7, 0.9, 0.02
    rise = dm.static_rise(h2)
    assert el.pump_head(dm.curve(dm.DROOPING), speed, setpoint) < rise - el.STATE_MARGIN
    line = dm.PumpLine(dm.DROOPING, h2, speed=speed, control=dm.controlled(setpoint, 0.5))
    state = api.solve(line.project())
    assert_no_flow(state, rise, speed)
    assert state["pumpResults"]["PU"]["control"]["state"] == "no_flow"
    assert_band_flag(reversal(state), rise, speed)


# --------------------------------------------------------------------------- CS-3


def not_converged_message(state: dict[str, Any]) -> str:
    """The convergence message of a solve that did not converge, which the one NOT_CONVERGED
    flag carries too."""
    assert not state["converged"]
    message: str = state["convergence"]["message"]
    found = flags(state, "NOT_CONVERGED")
    assert len(found) == 1, found
    assert message in found[0]["message"], (message, found[0]["message"])
    return message


SUGGESTS_A_RAISE = ("rais", "increas", "higher", "larger", "more iterations")
"""Words one of which a suggestion to raise Maximum iterations uses (the contract's meaning;
its wording is the builder's)."""
SAYS_IT_IS_THE_LARGEST = (
    "largest allowed",
    "largest value",
    "largest the schema",
    "highest allowed",
    "maximum allowed",
    "allowed maximum",
    "upper limit",
    "cannot be raised",
    "can't be raised",
    "no higher",
    "no larger",
)
"""Words one of which a message saying Maximum iterations is already the schema's largest value
uses (the contract's meaning; "1000" alone would not do, since "not converged after 1000
iterations" quotes it already, nor "largest" alone, which "largest flow change" holds)."""


def says_largest(message: str) -> bool:
    return any(words in message.lower() for words in SAYS_IT_IS_THE_LARGEST)


def suggests_a_raise(message: str) -> bool:
    text = message.lower()
    for words in SAYS_IT_IS_THE_LARGEST:
        text = text.replace(words, "")
    return any(word in text for word in SUGGESTS_A_RAISE)


def assert_still_converging(message: str, *, at_the_largest: bool) -> None:
    """The contract's words for a solve still converging at its limit: "still converging",
    "Maximum iterations", never "keep returning to this state"; below the schema's largest a
    suggestion to raise it, at the largest a statement that it is the largest instead."""
    assert STILL in message, message
    assert MAX_ITERATIONS in message, message
    assert CYCLING not in message, message
    assert says_largest(message) is at_the_largest, message
    assert suggests_a_raise(message) is not at_the_largest, message


def active_spool(spool: dm.PrvSpool) -> float:
    """The closed-form flow, with V active there by prvstatus (an active steady state exists,
    TSD §12 item 5)."""
    q = spool.spool_flow()
    assert spool.active_problem(q) is None
    return q


@pytest.mark.parametrize("length", [0.3, 1.0])
def test_prv_spool_at_the_default_limit_says_still_converging(api: Api, length: float) -> None:
    """CS-3's example at 0.3 m and 1 m: not converged at the default 100 iterations (unchanged),
    the message (and the flag's) says the solve was still converging at Maximum iterations and
    suggests raising it, never that the updates keep returning to this state."""
    spool = dm.PrvSpool(length)
    q = active_spool(spool)
    assert 1.0 < spool.contraction_ratio(q) < 1.2  # the slow lag of TSD §12 item 5
    message = not_converged_message(api.solve(spool.project()))
    assert_still_converging(message, at_the_largest=False)


def test_prv_spool_falling_slowly_at_the_default_limit_says_still_converging(api: Api) -> None:
    """A 0.1 m spool from R1 at 200 m (V active at about 7.6 m/s), r ≈ 1.017: its largest flow
    change falls in every iteration, by about 1/r (TSD §12 item 5), and it converges once
    Maximum iterations is raised to 1000 (``test_prv_spool_that_converges_…[0.1m-1000]``). At
    the default it is still converging, so the words must say so, not blame cycling."""
    spool = dm.PrvSpool(0.1, r1=200.0)
    q = active_spool(spool)
    assert 1.0 < spool.contraction_ratio(q) < 1.02
    message = not_converged_message(api.solve(spool.project()))
    assert_still_converging(message, at_the_largest=False)


@pytest.mark.parametrize(
    ("length", "tolerance"),
    [
        pytest.param(0.13, 1.0e-12, id="0.13m-tol1e-12"),
        pytest.param(0.05, None, id="0.05m-default-tol"),
    ],
)
def test_prv_spool_at_the_schemas_largest_limit_says_so(
    api: Api, length: float, tolerance: float | None
) -> None:
    """At the schema's largest Maximum iterations, 1000, from R1 at 1000 m: a 0.13 m spool
    (r ≈ 1.022) with the tolerance tightened to 10⁻¹², and a 0.05 m spool (r ≈ 1.008, (1/r)¹⁰⁰⁰
    ≈ 2·10⁻⁴) at the default 10⁻⁹, each still converging at the limit. The message says so and,
    with no larger value allowed, says it is the largest rather than suggesting a raise."""
    spool = dm.PrvSpool(
        length, max_iterations=dm.SCHEMA_MAX_ITERATIONS, r1=1000.0, tolerance=tolerance
    )
    q = active_spool(spool)
    assert 1.0 < spool.contraction_ratio(q) < 1.03
    message = not_converged_message(api.solve(spool.project()))
    assert_still_converging(message, at_the_largest=True)


@pytest.mark.parametrize(
    ("length", "max_iterations", "r1"),
    [
        pytest.param(5.0, None, 50.0, id="5m-default"),
        pytest.param(0.3, 1000, 50.0, id="0.3m-1000"),
        pytest.param(0.1, 1000, 200.0, id="0.1m-1000"),
    ],
)
def test_prv_spool_that_converges_is_active_at_its_closed_form_flow(
    api: Api, length: float, max_iterations: int | None, r1: float
) -> None:
    """A 5 m spool (r ≈ 2) at the default, the 0.3 m spool and the 0.1 m spool from 200 m at
    1000 iterations: converged, V active, both lines at the root of h_set(Q) − h_L2(Q) = H_R2;
    V's outlet EGL h_set(Q), R2's head 5 m."""
    spool = dm.PrvSpool(length, max_iterations=max_iterations, r1=r1)
    q = active_spool(spool)
    state = api.solve(spool.project())
    assert state["converged"], state["convergence"]["message"]
    assert state["valveResults"]["V"]["state"] == "active"
    for cid in ("L1", "L2"):
        assert flow_ok(state["linkResults"][cid]["flow"], q), (cid, q)
    assert head_ok(state["nodeResults"]["V:outlet"]["egl"], spool.held_head(q))
    assert head_ok(state["nodeResults"]["R2:port_1"]["egl"], dm.H_R2_SPOOL)
    assert not flags(state, "NOT_CONVERGED")


def test_status_cycling_is_never_called_still_converging(api: Api) -> None:
    """A speed-controlled pump at its minimum speed 0.5 in that speed's drooping band (7.5,
    7.75] m (static rise 7.6 m), its setpoint 0.002 m³/s below what it passes there: N2 closes
    it against S_min, C1 re-opens it against S_max (TSD §5.4, §12 item 3), and the solve ends
    not converged by status cycling, which the CS-3 rule must not call still converging."""
    h2, setpoint, min_speed = 9.6, 0.002, 0.5
    line = dm.PumpLine(dm.DROOPING, h2, control=dm.controlled(setpoint, min_speed))
    rise = dm.static_rise(h2)
    _, low_peak = dm.curve_peak(dm.DROOPING, min_speed)
    assert dm.shutoff(dm.DROOPING, min_speed) < rise < low_peak
    system = (
        rise + line.suction.head_loss(setpoint, dm.NU) + line.discharge.head_loss(setpoint, dm.NU)
    )
    at_min = el.pump_head(dm.curve(dm.DROOPING), min_speed, setpoint)
    assert at_min - system >= el.STATE_MARGIN  # passes more than the setpoint at minimum speed
    state = api.solve(line.project())
    assert not state["converged"]
    message: str = state["convergence"]["message"]
    assert STILL not in message
    assert "PU" in message
