"""Inputs at the schema's bounds, slice C of the solver limits, through the public API
(docs/proposals/solver-limits.md §5 SB-1, SB-3 and OP-1/OP-2; CLAUDE.md D6, D7, D9, D10, D12, D20;
METHOD_VERSION 1.6.7's branch).

Written from the proposal, the decisions, the models and the contract by a tester who did not
read ``services/``. Every case posts ``POST /api/v1/solve`` through FastAPI's TestClient
(``test_messages_a2.Api``, its client addresses) and checks the response against the closed forms
of ``derivations_schema_bounds`` (the suite's own laws and ``derivations_orifice``'s 60-digit eq.
(4)), never solver code. D6 (as ``test_reference_cases`` reads it): flows within 0.5 % or 10⁻⁹
m³/s, heads within 0.5 % or 0.01 m, pressures within 0.5 % or ρg·0.01 m, whichever is looser; a
connection's head loss (EGL at one end minus the other) within 0.5 % or 0.01 m of the closed
form's, where doubles near its heads can state it (``ds.loss_resolvable``).

**SB-1** (the contract: where an inner solve meets a singular step that a bridge step can take,
the loop runs again with bridge steps; a nearly closed valve before a plug or an assigned flow
converges to its closed form). Six lines: three before a plug, every flow 0 and every EGL 10 m;
three before an assigned flow, every flow Q_AF and the far side's EGLs the near side's minus the
valve's c Q_AF², with BELOW_VAPOR_PRESSURE at exactly the far side's ports.

**SB-3** (the contract: an active check valve whose cracking head Δp_c/(ρg) overflows starts
closed and stays closed; its words give the cracking head as above the largest double, no text
says inf or nan, and crackingHead is left out of the details). Forward and reverse at 5·10⁻³⁰⁵
kg/m³, and the same lines at 10⁻³⁰² kg/m³, where the cracking head is finite, as the control.

**OP-1/OP-2** (the contract: where the reported flow is 0, the solved head loss h is not 0 and the
plate has taps, the reading is ρgh(1 − β⁴)/(C_M²β⁴K(C_L)); a negative h raises the reverse-flow
CORRELATION_OUT_OF_RANGE; a plate on a dead-end link reads 0). D20's documented plate (97,952.9 Pa
by the derivation) and OP-2's plate, forward and reversed, and both before a plug.

Measured before slice C (2026-12-15, HEAD bcdc71d, the committed METHOD_VERSION 1.6.7 of slices
D and A, ``git archive`` into a scratch copy with these two files, run with ``-n 0``): 14 of the
17 fail, every one that reads a slice C answer: the six SB-1 lines and both overflowing check
valves end not converged (``converged`` false, the messages in ``derivations_schema_bounds``'
docstring), the documented plate reads null and OP-2's 0.0 Pa (every value assertion before the
reading passing), neither reversed plate's flag is reached, and both plates before a plug end
singular. The 3 that pass there check what must not change: the two finite-side controls and the
derivation's own number. On the slice C working tree (2026-12-15, ``services/`` as its
implementers left it, uncommitted): 17 pass, on OpenBLAS's SkylakeX and Haswell kernels.
"""

import math
import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.reference import derivations_orifice as do
from tests.reference import derivations_schema_bounds as ds
from tests.reference.test_messages_a2 import Api, flags

RELATIVE = 0.005
FLOW_FLOOR = 1.0e-9  # m³/s
HEAD_FLOOR = ds.HEAD_FLOOR  # m
COEFFICIENT_RELATIVE = Decimal("1e-12")
"""A value the inputs fix, or the reading at the solve's own head loss, against the exact one:
far above the rounding of doubles (~10⁻¹⁵), far below the 1.16·10⁻³ that separates the reading
from the permanent loss ρgh (as ``test_orifice_refusal_bounds``)."""
NON_FINITE_WORD = re.compile(r"(?<![A-Za-z])(inf|infinity|nan)(?![A-Za-z])", re.IGNORECASE)
"""'inf', '-inf', 'Infinity' or 'nan' as a word: how a number that is not finite prints."""


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


def within(got: float | None, want: float, floor: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), floor)


def assert_flows(state: dict[str, Any], want: dict[str, float]) -> None:
    links = state["linkResults"]
    assert set(links) == set(want), sorted(links)
    for cid, q in want.items():
        assert within(links[cid]["flow"], q, FLOW_FLOOR), (cid, links[cid]["flow"], q)


def assert_heads(state: dict[str, Any], want: dict[str, float]) -> None:
    """Exactly these ports have heads (no section is closed off), each within D6."""
    nodes = state["nodeResults"]
    assert set(nodes) == set(want), sorted(nodes)
    for key, h in want.items():
        assert within(nodes[key]["egl"], h, HEAD_FLOOR), (key, nodes[key]["egl"], h)


def assert_pressures(state: dict[str, Any], want: dict[str, float], rho: float) -> None:
    nodes = state["nodeResults"]
    floor = rho * ds.G * HEAD_FLOOR
    for key, p in want.items():
        assert within(nodes[key]["pressure"], p, floor), (key, nodes[key]["pressure"], p)


def assert_losses(
    state: dict[str, Any], pairs: dict[str, tuple[str, str]], want: dict[str, float]
) -> None:
    """Each connection's EGL(from) − EGL(to) within D6 of the closed form's, where resolvable."""
    nodes = state["nodeResults"]
    for cid, (a, b) in pairs.items():
        h_a, h_b = nodes[a]["egl"], nodes[b]["egl"]
        if not ds.loss_resolvable(h_a, h_b):
            continue
        assert within(h_a - h_b, want[cid], HEAD_FLOOR), (cid, h_a - h_b, want[cid])


def converged(state: dict[str, Any]) -> None:
    assert state["converged"] is True, state["convergence"]
    assert flags(state, "NOT_CONVERGED") == []


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def numbers(value: Any) -> Iterator[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield float(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from numbers(item)
    elif isinstance(value, list):
        for item in value:
            yield from numbers(item)


def assert_no_non_finite(state: dict[str, Any]) -> None:
    """No text says inf or nan, and every number is finite (proposal §5 SB-3; CLAUDE.md: no
    'inf' or 'nan' in any text)."""
    for text in strings(state):
        assert NON_FINITE_WORD.search(text) is None, text
    for x in numbers(state):
        assert math.isfinite(x), x


# --------------------------------------------------------------------------- SB-1


@pytest.mark.parametrize("line", ds.NEARLY_CLOSED, ids=lambda line: line.label)
def test_a_nearly_closed_valve_converges_to_its_closed_form(
    api: Api, line: ds.NearlyClosedLine
) -> None:
    """SB-1: converged; every link at the closed form's flow (0 before the plug, Q_AF before the
    assigned flow); every port's EGL and static pressure, and each connection's and V1's head
    loss, within D6 of the closed form; V1 open, passing that flow with c Q|Q| across it; and the
    physically invalid ports flagged exactly: none before the plug, the far side's before the
    assigned flow (``BELOW_VAPOR_PRESSURE``, SDD §4.10)."""
    heads = line.egl()

    state = api.solve(line.project())

    converged(state)
    assert_flows(state, line.flows())
    assert_heads(state, heads)
    assert_pressures(state, line.pressures(), ds.dv.FLUID_A[1])
    q = line.flow
    assert_losses(
        state,
        {"L1": ("R1:port_1", "V1:inlet"), "L2": ("V1:outlet", line.end)},
        {
            "L1": line.line_in.head_loss(q, line.nu),
            "L2": line.line_out.head_loss(q, line.nu),
        },
    )
    valve = state["valveResults"]["V1"]
    assert valve["state"] == "open", valve
    assert within(valve["flow"], q, FLOW_FLOOR), valve
    assert within(valve["headLoss"], line.valve_head_loss(), HEAD_FLOOR), (
        valve["headLoss"],
        line.valve_head_loss(),
    )
    invalid = {(f["code"], f["componentId"]) for f in state["flags"] if f["severity"] == "invalid"}
    assert invalid == {("BELOW_VAPOR_PRESSURE", cid) for cid in line.below_vapor()}, invalid
    assert line.below_vapor() == (set() if line.demand is None else {"V1", "AF1"})


# --------------------------------------------------------------------------- SB-3


def assert_closed_check_valve(state: dict[str, Any], line: ds.CheckValveLine) -> dict[str, Any]:
    """V1 closed at no flow, each side at its own reservoir's head, and its CHECK_VALVE_CLOSED
    flag with the head across it; returns the flag."""
    converged(state)
    assert_flows(state, {"L1": 0.0, "L2": 0.0})
    assert_heads(state, line.egl())
    assert_pressures(state, line.pressures(), line.density)
    valve = state["valveResults"]["V1"]
    assert (valve["state"], valve["flow"]) == ("closed", 0.0), valve
    closed = [f for f in flags(state, "CHECK_VALVE_CLOSED") if f["componentId"] == "V1"]
    assert len(closed) == 1, state["flags"]
    details = closed[0]["details"]
    assert within(details["headDifference"], line.head_difference, HEAD_FLOOR), details
    return closed[0]


@pytest.mark.parametrize("forward", [True, False], ids=["forward", "reverse"])
def test_a_check_valve_whose_cracking_head_overflows_stays_closed(api: Api, forward: bool) -> None:
    """SB-3, 5·10⁻³⁰⁵ kg/m³ (Δp_c/(ρg) = +∞ with fluids' g, guarded): converged with V1 closed,
    no flow, R1's side at R1's head and R2's at R2's; CHECK_VALVE_CLOSED keeps headDifference
    and has no crackingHead; some text gives the cracking head as above the largest double
    (1.79769e+308), and no text says inf or nan."""
    line = ds.overflowing_check_line(forward)
    assert line.cracking_head() == math.inf

    state = api.solve(line.project())

    flag = assert_closed_check_valve(state, line)
    assert "crackingHead" not in flag["details"], flag["details"]
    assert any(ds.LARGEST_DOUBLE_PRINT in text for text in strings(state)), [
        f["message"] for f in state["flags"]
    ]
    assert_no_non_finite(state)


@pytest.mark.parametrize("forward", [True, False], ids=["forward", "reverse"])
def test_the_same_check_valve_on_the_finite_side_is_closed_the_same_way(
    api: Api, forward: bool
) -> None:
    """The control, 10⁻³⁰² kg/m³ (Δp_c/(ρg) ≈ 1.02·10³⁰⁷ m, finite): the same state, flows and
    heads as the overflowing case, with crackingHead Δp_c/(ρg) within D6 (passes before slice C
    too: the closed form is continuous across the edge)."""
    line = ds.finite_side_check_line(forward)

    state = api.solve(line.project())

    flag = assert_closed_check_valve(state, line)
    assert within(flag["details"]["crackingHead"], line.cracking_head(), HEAD_FLOOR), flag
    assert_no_non_finite(state)


# --------------------------------------------------------------------------- OP-1/OP-2


def plate_result(state: dict[str, Any], plate: ds.ReadingPlate) -> dict[str, Any]:
    """O1's result, with the values its inputs fix checked as C15-C18 check them (10⁻¹²): C_L =
    C_e r(Re_lo), r(Re_lo), Re_lo, K(C_L), and C_M = C_e as entered."""
    result: dict[str, Any] = state["orificeResults"]["O1"]
    for key, want in (
        ("dischargeCoefficient", plate.held),
        ("tapCoefficientRatio", plate.ratio),
        ("coefficientReynoldsNumber", plate.re_lo),
        ("lossCoefficient", plate.loss_coefficient),
    ):
        got = result[key]
        assert got is not None, key
        assert abs(Decimal(got) - want) <= COEFFICIENT_RELATIVE * abs(want), (key, got, want)
    assert result["meterDischargeCoefficient"] == plate.entered
    return result


@pytest.mark.parametrize("plate", ds.READING_PLATES, ids=lambda plate: plate.label)
def test_a_plate_at_a_reported_zero_flow_reads_its_true_differential_pressure(
    api: Api, plate: ds.ReadingPlate
) -> None:
    """OP-1/OP-2: converged at a reported flow of 0 with the line's ±10 m across the plate; its
    reading is ρgh(1 − β⁴)/(C_M²β⁴K(C_L)) (97,952.9 Pa for the documented plate, 97,757.0 Pa for
    OP-2's, negative reversed) within D6 of the closed form, and at the solve's own head loss
    within 10⁻¹² (which D6 alone cannot tell from the permanent loss ρgh); reversed, O1 raises
    CORRELATION_OUT_OF_RANGE with limit reverseFlow, forward it does not."""
    plate.require_round_off_flow()
    want = plate.reading()

    state = api.solve(plate.project())

    converged(state)
    assert_flows(state, {"L1": 0.0, "L2": 0.0})
    assert_heads(
        state,
        {
            "R1:port_1": plate.levels[0],
            "O1:inlet": plate.levels[0],
            "O1:outlet": plate.levels[1],
            "R2:port_1": plate.levels[1],
        },
    )
    result = plate_result(state, plate)
    assert result["flow"] == 0.0, result  # the case's premise: a round-off flow reported as 0
    assert within(result["headLoss"], plate.head, HEAD_FLOOR), result
    assert within(
        result["pressureLoss"], plate.rho * ds.G * plate.head, plate.rho * ds.G * HEAD_FLOOR
    ), result
    reading = result["differentialPressure"]
    assert reading is not None, result
    assert within(reading, float(want), plate.rho * ds.G * HEAD_FLOOR), (reading, want)
    at_own_head = plate.reading_at(result["headLoss"])
    assert abs(Decimal(reading) - at_own_head) <= COEFFICIENT_RELATIVE * abs(at_own_head), (
        reading,
        at_own_head,
    )
    reverse = [
        f
        for f in flags(state, "CORRELATION_OUT_OF_RANGE")
        if f["componentId"] == "O1" and (f["details"] or {}).get("limit") == "reverseFlow"
    ]
    assert len(reverse) == (1 if plate.head < 0 else 0), state["flags"]
    assert_no_non_finite(state)


@pytest.mark.parametrize("plate", ds.DEAD_END_PLATES, ids=lambda plate: plate.label)
def test_a_plate_before_a_plug_reads_zero(api: Api, plate: ds.ReadingPlate) -> None:
    """A plate on a dead-end link: converged, no flow, every EGL 10 m, no head loss across O1,
    and a reading of 0 (the closed form; exactly 0 by the contract, "0 on a dead-end link")."""
    plate.require_round_off_flow()

    state = api.solve(plate.project())

    converged(state)
    assert_flows(state, {"L1": 0.0, "L2": 0.0})
    assert_heads(
        state, dict.fromkeys(("R1:port_1", "O1:inlet", "O1:outlet", "P1:port_1"), ds.LEVEL)
    )
    result = plate_result(state, plate)
    assert result["flow"] == 0.0, result
    assert within(result["headLoss"], 0.0, HEAD_FLOOR), result
    reading = result["differentialPressure"]
    assert reading is not None, result
    assert within(reading, 0.0, plate.rho * ds.G * HEAD_FLOOR), result
    assert reading == 0.0, result
    assert_no_non_finite(state)


def test_the_documented_plate_reads_about_97953_pa() -> None:
    """The derivation's number for D20's documented plate, against the records' 97,952.9 Pa
    (D20, loose-ends.md §7 OP-1: 'v|v| first: 97952.94871614972 Pa'), and r(Re_lo)² of its
    permanent loss, which K ≈ (1 − β⁴)/(C_L²β⁴) at so small a C implies."""
    plate = ds.READING_PLATES[0]
    reading = plate.reading()
    assert abs(reading - Decimal("97952.9")) < Decimal("0.05"), reading
    permanent = Decimal(plate.rho) * Decimal(ds.G) * Decimal(plate.head)
    ratio = reading / permanent
    assert abs(ratio - plate.ratio**2) < Decimal("1e-15"), (ratio, plate.ratio**2)
    assert do.loss_factor(ds.PLATE_PIPE, ds.PLATE_BORE, plate.held) < do.LARGEST_DOUBLE
