"""A solve still converging at its iteration limit (proposal loose-ends.md §3 CS-3).

Where the status rules keep returning to a state whose inner solve failed only by reaching its
iteration limit while still converging steadily (``gga.steady_decline``), or where such a solve
ends the outer loop with no control active, the solve's message says so, with the decline that
shows it: its largest flow change, and its largest energy residual where its energy test failed
and that residual fell steadily too. Where each quantity still outside its tolerance falls at a
steady rate, the words estimate the further iterations they need at those rates (the larger of
the two), saying what the estimate counts; they suggest raising Maximum iterations whatever the
estimate (saying so where the estimate goes past the schema's largest value), or say that
Maximum iterations is that value already; they never say that the updates "keep returning to
this state". Where the same message says that no steady state exists or that controls are
over-controlled, the words are as before. Values and convergence do not change: only the words.
Method 1.6.7 (proposal solver-limits.md §3): far from where it converges, a slow, steady decline
holds too (D2); no estimate rests on a link other than the one farthest outside its tolerance
(D3); with no control active and status rules in the network, the words name the statuses
reached (D4b); a window's first and last values print as a fall (D6a), and a value's last-resort
print never ends in a 5 just past its third digit but at an exact tie (D6b).

Every expected decline is derived in the test: from a closed form of Newton's iteration on a law
whose slope is scaled (the flow error contracts by 1 − 1/α per step), or from a sequence written
out here. The PRV networks are the reproduction of CS-3 (tank R1 at 50 m, 100 m of 0.1 m pipe,
PRV V at 5.05 m of water, a spool of 0.1 m pipe with an exit into tank R2 at 5 m).
"""

import itertools
import json
import math
import random
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

import numpy as np
import pytest
from fluids.constants import g

from opensolve_pipe.models.project import Project, SolverOptions
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import gga, solve_project, status
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.gga import (
    CONTINUITY_ATOL,
    ENERGY_ROUNDOFF,
    ENERGY_TOL,
    STEADY_DECLINE_FLOOR,
    STEADY_DECLINE_ITERATIONS,
    STEADY_DECLINE_REMAINING,
    STEADY_DECLINE_SPREAD,
    SteadyDecline,
    solve_gga,
    steady_decline,
)
from opensolve_pipe.services.solver.network import (
    NORMAL,
    LinkKind,
    SolverLink,
    SolverNetwork,
    SolverNode,
)
from opensolve_pipe.services.solver.status import MAX_ITERATIONS_ALLOWED
from opensolve_pipe.services.solver.system_curve import system_curve
from tests.differential.corpus import with_solver_options
from tests.differential.generator import ASSIGNED_FLOW, generate

from .helpers import (
    assigned_flow,
    connection,
    custom_fluid,
    make_project,
    reservoir,
    tee,
    two_reservoirs,
)
from .test_m3_solve import DB, DR, pump, pump_curve, wye

RHO, MU = 998.0, 1.0e-3  # test inputs (custom fluid)
SETPOINT = 5.05 * RHO * g  # Pa(g): 5.05 m of water, CS-3's setting (49,424.5 Pa)
OLD_TAIL = "; the status and branch-loss updates keep returning to this state (control valves: V)"
WINDOW = STEADY_DECLINE_ITERATIONS + 1  # flow changes the rule reads


def valve(cid: str, vtype: str, **kw: Any) -> dict[str, Any]:
    return {
        "type": "valve",
        "valveType": vtype,
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "ports": [{"id": "inlet", "nominalSize": 0.1}, {"id": "outlet", "nominalSize": 0.1}],
        **kw,
    }


def prv_spool(
    spool: float,
    *,
    setpoint: float = SETPOINT,
    max_iterations: int = 100,
    tolerance: float = 1.0e-9,
) -> Project:
    """R1 (50 m) -> L1 (100 m of 0.1 m) -> PRV V -> L2 (``spool`` m of 0.1 m, exit) -> R2 (5 m)."""
    comps = [
        reservoir("R1", level=50.0),
        valve("V", "prv", setpoint=setpoint),
        reservoir("R2", level=5.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("V", "inlet"), length=100.0, diameter=0.1),
        connection(
            "L2",
            ("V", "outlet"),
            ("R2", "port_1"),
            length=spool,
            diameter=0.1,
            fittings=[{"type": "exit"}],
        ),
    ]
    return make_project(
        comps,
        conns,
        fluid=custom_fluid(RHO, MU),
        max_iterations=max_iterations,
        tolerance=tolerance,
    )


def not_converged_message(result: SolvedState) -> str:
    """The solve's message, after checking that the NOT_CONVERGED flag carries the same."""
    assert not result.converged
    [flag] = [f for f in result.flags if f.code == "NOT_CONVERGED"]
    assert flag.message == f"the solve did not converge: {result.convergence.message}"
    return result.convergence.message


NEW_WORDS = re.compile(
    r"^not converged after (?P<limit>\d+) iterations \(largest flow change (?P<dq>\S+) m³/s, "
    r"continuity residual \S+ m³/s, energy residual (?P<de>\S+) m\); the solve "
    r"(?P<state>of this state |in the statuses reached |in the branch losses reached "
    r"|in the statuses and branch losses reached )?was still converging when it reached "
    r"Maximum iterations "
    r"\((?P=limit)\): its largest flow change fell in each of its last "
    rf"{STEADY_DECLINE_ITERATIONS} iterations, from (?P<first>\S+) m³/s to (?P<last>\S+) m³/s, "
    r"each time to (?P<ratio>\S+) or less of the one before"
    r"(?:, ending within its stop tolerance \((?P<within>\S+) m³/s\))?"
    r"(?:, and its largest energy residual fell in each of them too, from (?P<efirst>\S+) m to "
    r"(?P<elast>\S+) m, each time to (?P<eratio>\S+) or less of the one before)?"
    r"(?:; (?P<estimate>at th[^;]*))?; (?P<tail>.*)$"
)
ESTIMATES = {
    "flow": re.compile(
        r"at that rate it would reach its stop tolerance \((?P<stop>\S+) m³/s\) in about "
        r"(?P<further>\d+) further iterations?, an estimate for the flow change alone \(the "
        r"continuity and energy residuals must also meet their tolerances\)"
    ),
    "both": re.compile(
        r"at those rates its flow change would be within its stop tolerance \((?P<stop>\S+) "
        r"m³/s\) and its energy residual within its tolerance \((?P<tol>\S+) m\) in about "
        r"(?P<further>\d+) "
        r"further iterations?, an estimate for those two alone \(the continuity residual and "
        r"the other links' energy residuals must also meet their tolerances\)"
    ),
    "energy": re.compile(
        r"at that rate its energy residual would reach its tolerance \((?P<tol>\S+) m\) in "
        r"about (?P<further>\d+) further iterations?, an estimate for the energy residual alone "
        r"\(the continuity residual and the other links' energy residuals must also meet their "
        r"tolerances\)"
    ),
}
"""The three estimates: of the flow change alone (its energy test met), of both (each outside
its tolerance), of the energy residual alone (the flow change within its stop tolerance)."""


def still_words(message: str) -> dict[str, str | None]:
    """The parts of a message that says the solve was still converging (``NEW_WORDS``), with the
    estimate's kind ("flow", "both" or "energy", or None for no estimate) and its numbers."""
    found = NEW_WORDS.match(message)
    assert found is not None, message
    parts: dict[str, str | None] = dict(found.groupdict())
    parts |= {"kind": None, "stop": None, "tol": None, "further": None}
    if found["estimate"] is not None:
        kinds = [(k, m) for k, p in ESTIMATES.items() if (m := p.fullmatch(found["estimate"]))]
        assert len(kinds) == 1, found["estimate"]
        parts |= {"kind": kinds[0][0], **kinds[0][1].groupdict()}
    return parts


BACK = "the status and branch-loss updates lead back to this state (control valves: V)"
RAISE = f"raising Maximum iterations (at most {MAX_ITERATIONS_ALLOWED}) may let it converge"
PAST = (
    f"raising Maximum iterations to its largest ({MAX_ITERATIONS_ALLOWED}) may let it converge, "
    "though the estimate goes past it"
)
AT_THE_LARGEST = f"Maximum iterations is already the largest allowed ({MAX_ITERATIONS_ALLOWED})"
AFTER = "after which the status rules may change those statuses"
"""The words on a solve with no control active in a network with status rules (proposal
solver-limits.md §3 D4b): only the solve in the statuses reached is known to be converging."""
RAISE_RULED = f"{RAISE}, {AFTER}"
PAST_RULED = (
    f"raising Maximum iterations to its largest ({MAX_ITERATIONS_ALLOWED}) may let it converge "
    f"(though the estimate goes past it), {AFTER}"
)
AFTER_LOSSES = "after which the branch-loss updates may change those losses"
AFTER_BOTH = "after which the status and branch-loss updates may change them"
"""The words on a solve with no control active in a network with crane-model branches, whose
losses the outer loop updates once a solve converges, without and with status rules (review of
slice D, finding D4b-branch-updates): only the solve in the losses (and statuses) reached is known
to be converging."""
RAISE_LOSSES = f"{RAISE}, {AFTER_LOSSES}"
RAISE_BOTH = f"{RAISE}, {AFTER_BOTH}"
PAST_LOSSES = (
    f"raising Maximum iterations to its largest ({MAX_ITERATIONS_ALLOWED}) may let it converge "
    f"(though the estimate goes past it), {AFTER_LOSSES}"
)
PAST_BOTH = (
    f"raising Maximum iterations to its largest ({MAX_ITERATIONS_ALLOWED}) may let it converge "
    f"(though the estimate goes past it), {AFTER_BOTH}"
)


# ------------------------------------------------------------------ the PRV on a short spool


@pytest.mark.parametrize(("spool", "kind"), [(0.3, "both"), (1.0, "flow")])
def test_a_prv_on_a_short_spool_is_reported_still_converging(spool: float, kind: str) -> None:
    """CS-3: at the default 100 iterations the active PRV's solve is still converging (its
    largest flow change falling every iteration), and the words say so and suggest raising
    Maximum iterations, rather than blaming status cycling. On the 0.3 m spool the energy
    residual (0.000284 m) is above its tolerance too and falls steadily: the words give its
    decline and an estimate for both; on the 1 m spool it is within its tolerance (2.83e-9 m), and
    the estimate is for the flow change alone."""
    message = not_converged_message(solve_project(prv_spool(spool)))
    assert "keep returning to this state" not in message
    found = still_words(message)
    assert found["limit"] == "100"
    assert found["state"] == "of this state "  # "the solve of this state"
    # The window's last change is the change the inner message reports (both at 3 digits).
    assert found["last"] == found["dq"]
    assert float(found["last"]) < float(found["first"])
    assert 0.0 < float(found["ratio"]) < 1.0
    # The decline's rate is steady, so the words estimate the further iterations; the estimate
    # keeps the limit within the schema's largest, and the words suggest a raise.
    assert found["further"] is not None
    assert 0 < int(found["further"]) <= MAX_ITERATIONS_ALLOWED - 100
    assert found["tail"] == f"{BACK}, and {RAISE}"
    assert found["within"] is None  # the flow change is above its stop tolerance
    assert found["kind"] == kind
    if kind == "both":  # the energy window's last residual is the one the inner message reports
        assert found["elast"] == found["de"]
        assert float(found["elast"]) < float(found["efirst"] or "nan")
    else:
        assert found["efirst"] is None


def test_the_short_spools_printed_ratio_bounds_its_largest_ratio() -> None:
    """The 0.3 m spool's largest ratio, 0.95139…, is printed rounded up, 0.952, so that "each
    time to 0.952 or less of the one before" is true (round 2's review, N2: rounded to nearest
    it read 0.951, below the ratio)."""
    project = prv_spool(0.3)
    built = build_network(project, fluid_properties(project.fluid))
    outer = status.run_outer_loop(built, tolerance=1e-9, max_iterations=100)
    decline = outer.residual_solve.still_converging
    assert decline is not None
    assert 0.9513 < decline.ratio < 0.9514
    found = still_words(outer.message)
    assert found["state"] == "of this state "
    assert found["ratio"] == "0.952"
    assert Fraction(decline.ratio) <= Fraction(found["ratio"]) < 1


def test_the_short_spool_converges_with_more_iterations() -> None:
    """The ground truth of the words above: with Maximum iterations at its largest, the 0.3 m
    spool converges with the PRV active (loose-ends.md §3 CS-3 measured 340 iterations)."""
    result = solve_project(prv_spool(0.3, max_iterations=MAX_ITERATIONS_ALLOWED))
    assert result.converged
    assert result.valve_results["V"].state == "active"


def two_prvs_in_series(max_iterations: int) -> Project:
    """R1 (80 m) -> L1 (100 m of 0.1 m) -> PRV V1 (300,000 Pa(g)) -> L2 (0.3 m of 0.1 m) -> PRV
    V2 (CS-3's setting) -> L3 (0.3 m of 0.1 m, exit) -> R2 (5 m) (test inputs: the review of
    A2's round 2, measured again for proposal solver-limits.md §3 D2)."""
    comps = [
        reservoir("R1", level=80.0),
        valve("V1", "prv", setpoint=300_000.0),
        valve("V2", "prv", setpoint=SETPOINT),
        reservoir("R2", level=5.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("V1", "inlet"), length=100.0, diameter=0.1),
        connection("L2", ("V1", "outlet"), ("V2", "inlet"), length=0.3, diameter=0.1),
        connection(
            "L3",
            ("V2", "outlet"),
            ("R2", "port_1"),
            length=0.3,
            diameter=0.1,
            fittings=[{"type": "exit"}],
        ),
    ]
    return make_project(comps, conns, fluid=custom_fluid(RHO, MU), max_iterations=max_iterations)


def test_two_prvs_in_series_are_still_converging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Proposal solver-limits.md §3 D2: at 100 iterations the solve of V1's active state falls in
    each of its last ten iterations by about 0.955, slowly and steadily, far from where it
    converges (its remaining change, estimated from its decline, about the whole flow, more than
    STEADY_DECLINE_REMAINING; measured). Before, the words said that the updates keep returning
    to this state; now they say that the solve of this state was still converging, and suggest
    a raise. The same inner solve from the same start converges, and with the schema's largest
    Maximum iterations the project converges with both PRVs active (measured: 340 iterations)."""
    message, found = still_converging_solves(two_prvs_in_series(100), monkeypatch)
    assert "keep returning" not in message
    words = still_words(message)
    assert words["limit"] == "100"
    assert words["state"] == "of this state "
    back = "the status and branch-loss updates lead back to this state (control valves: V1)"
    assert words["tail"] == f"{back}, and {RAISE}"
    assert found
    assert all(again.converged for _, again in found)
    done = solve_project(two_prvs_in_series(MAX_ITERATIONS_ALLOWED))
    assert done.converged
    assert {k: v.state for k, v in done.valve_results.items()} == {"V1": "active", "V2": "active"}


def test_the_largest_maximum_iterations_is_the_schemas() -> None:
    """The bound the words name is the schema's (SolverOptions.maxIterations), not a copy."""
    schema = SolverOptions.model_json_schema()["properties"]["maxIterations"]
    assert schema["maximum"] == MAX_ITERATIONS_ALLOWED


def test_at_the_largest_maximum_iterations_the_words_say_so() -> None:
    """A 0.08 m spool with V at 49,000 Pa(g) (test inputs) is still converging after 1,000
    iterations: the words say that Maximum iterations is already the largest allowed, and do not
    suggest raising it."""
    project = prv_spool(0.08, setpoint=49_000.0, max_iterations=MAX_ITERATIONS_ALLOWED)
    message = not_converged_message(solve_project(project))
    found = still_words(message)
    assert found["state"] == "of this state "
    assert found["limit"] == str(MAX_ITERATIONS_ALLOWED)
    assert found["further"] is not None
    assert int(found["further"]) > 0
    assert found["tail"] == f"{BACK}, and {AT_THE_LARGEST}"
    assert "raising" not in message


def test_an_estimate_past_the_largest_maximum_iterations_still_suggests_a_raise() -> None:
    """The same 0.08 m spool at the default 100 iterations: still converging (its remaining
    change, estimated from its decline, is about 0.14 of its flow, within
    STEADY_DECLINE_REMAINING), but at its steady rate the flow change needs more further
    iterations than the schema's largest Maximum iterations leaves, and indeed it has not
    converged at that largest value (``test_at_the_largest_maximum_iterations_the_words_say_so``).
    The words give the estimate, say that it goes past that largest value, and still suggest
    raising Maximum iterations to it: an estimate never withholds the suggestion."""
    message = not_converged_message(solve_project(prv_spool(0.08, setpoint=49_000.0)))
    found = still_words(message)
    assert found["state"] == "of this state "
    assert found["limit"] == "100"
    assert found["further"] is not None
    assert 100 + int(found["further"]) > MAX_ITERATIONS_ALLOWED
    assert found["tail"] == f"{BACK}, and {PAST}"
    assert "already the largest" not in message


@dataclass(frozen=True)
class RuleCall:
    """One call of ``gga.steady_decline``: its last WINDOW flow changes, the iterate's largest
    flow and what the rule returned."""

    window: list[float]
    flow_scale: float
    held: SteadyDecline | None


def rule_calls(monkeypatch: pytest.MonkeyPatch) -> list[RuleCall]:
    """Every call of ``gga.steady_decline`` from now on, recorded (the rule itself unchanged)."""
    calls: list[RuleCall] = []
    real = gga.steady_decline

    def spy(changes: Any, flow_scale: float, *args: Any, **kwargs: Any) -> SteadyDecline | None:
        held = real(changes, flow_scale, *args, **kwargs)
        calls.append(RuleCall(list(changes)[-WINDOW:], flow_scale, held))
        return held

    monkeypatch.setattr(gga, "steady_decline", spy)
    return calls


@pytest.mark.parametrize(
    ("limit", "slow"),
    [(11, False), (12, True)],
    ids=["a-ratio-below-the-floor", "unsteady"],
)
def test_where_the_rule_does_not_hold_the_words_are_as_before(
    limit: int, slow: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 0.03 m spool with V at 49,000 Pa(g) (test inputs) at Maximum iterations 11 and 12 falls
    in each of the last ten iterations too, but far from where it converges, and neither slowly
    nor steadily: its remaining change, estimated from its decline, is about 0.77 of its flow,
    more than STEADY_DECLINE_REMAINING, and its ratios run from 0.587 (at 11, below
    STEADY_DECLINE_SLOW) or from 0.801 (at 12, at or above it but below the square of its largest,
    0.954², STEADY_DECLINE_SPREAD) to 0.95 (measured). The rule does not hold, and the message is
    today's, word for word. (At 100 the same spool falls slowly and steadily, and the rule holds:
    ``test_a_thin_spool_far_from_the_root_is_still_converging``; proposal solver-limits.md §3
    D2.)"""
    calls = rule_calls(monkeypatch)
    project = prv_spool(0.03, setpoint=49_000.0, max_iterations=limit)
    message = not_converged_message(solve_project(project))
    assert message.startswith(f"not converged after {limit} iterations (largest flow change ")
    assert message.endswith(OLD_TAIL)
    assert "still converging" not in message
    [call] = calls  # the active state's solve, which the message reports
    assert f"(largest flow change {call.window[-1]:.3g} m³/s," in message
    ratios = [b / a for a, b in itertools.pairwise(call.window)]
    assert len(call.window) == WINDOW
    assert max(ratios) < 1.0  # a fall in each iteration
    remaining = call.window[-1] * max(ratios) / (1.0 - max(ratios))
    assert remaining > STEADY_DECLINE_REMAINING * call.flow_scale
    assert (min(ratios) >= gga.STEADY_DECLINE_SLOW) is slow
    assert min(ratios) < max(ratios) ** STEADY_DECLINE_SPREAD
    assert call.held is None


def test_a_thin_spool_far_from_the_root_is_still_converging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same 0.03 m spool at the default 100 iterations falls by about 0.991 in each of its last
    ten iterations, far from where it converges (its remaining change, estimated from its decline,
    about 0.42 of its flow, more than STEADY_DECLINE_REMAINING), slowly and steadily (every ratio
    at least STEADY_DECLINE_SLOW, the smallest at least the square of the largest): the rule
    holds (proposal solver-limits.md §3 D2; before, the words said that the updates keep
    returning to this state). The words estimate the further iterations at those rates, and that
    estimate goes past the schema's largest Maximum iterations; they still suggest the raise. The
    estimate is short here: the same inner solve from the same start needs more further
    iterations than it says (measured: 2,049 estimated, 2,814 needed, 1.37 times; the review of
    D2), and the words stay true, since they say only what the declines would need at those
    rates and that more iterations may let it converge."""
    calls = rule_calls(monkeypatch)
    project = prv_spool(0.03, setpoint=49_000.0)
    message, found = still_converging_solves(project, monkeypatch, again_limit=5_000)
    assert "keep returning" not in message
    [call] = calls  # the active state's solve (its solve again from the same start converges)
    ratios = [b / a for a, b in itertools.pairwise(call.window)]
    remaining = call.window[-1] * max(ratios) / (1.0 - max(ratios))
    assert remaining > STEADY_DECLINE_REMAINING * call.flow_scale
    assert min(ratios) >= gga.STEADY_DECLINE_SLOW
    assert min(ratios) >= max(ratios) ** STEADY_DECLINE_SPREAD
    [(decline, again)] = found
    assert call.held == decline
    words = still_words(message)
    assert words["limit"] == "100"
    assert words["state"] == "of this state "
    assert words["within"] is None
    assert decline.further is not None
    assert words["further"] == str(decline.further)
    assert 100 + decline.further > MAX_ITERATIONS_ALLOWED
    assert words["tail"] == f"{BACK}, and {PAST}"
    # From the same start it converges, beyond the schema's largest Maximum iterations, and
    # later than the estimate: the estimate is short.
    assert again.converged
    assert again.iterations > MAX_ITERATIONS_ALLOWED
    assert again.iterations > 100 + decline.further


def test_only_the_words_change(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the rule switched off (``steady_decline`` never holding) the 0.3 m spool gives
    today's words; the two responses are otherwise identical, every value, flag detail and
    count of iterations included (the rule reads the iteration, it does not change it)."""
    with_rule = solve_project(prv_spool(0.3))
    monkeypatch.setattr(gga, "steady_decline", lambda *args, **kwargs: None)
    without = solve_project(prv_spool(0.3))
    old = not_converged_message(without)
    new = not_converged_message(with_rule)
    assert old.endswith(OLD_TAIL)
    head = old.removesuffix(OLD_TAIL)
    assert new.startswith(head + "; the solve of this state was still converging")
    dump_new = with_rule.model_dump(mode="json", by_alias=True)
    dump_old = without.model_dump(mode="json", by_alias=True)
    dump_new.pop("timestamp")
    dump_old.pop("timestamp")
    text = json.dumps(dump_new, sort_keys=True, ensure_ascii=False)
    assert new in text
    assert json.loads(text.replace(new, old)) == dump_old


# ------------------------------------------------------------- the rule on a closed form


@dataclass(frozen=True)
class SlopeScaledLaw:
    """h = c·Q, reporting α·c as its slope dh/dQ. Between two fixed heads Δ apart, Newton's step
    Q' = Q − (c·Q − Δ)/(α·c) leaves the flow error Q − Δ/c multiplied by 1 − 1/α: α = 1 is
    Newton exact (one step), α = 20 contracts by 0.95 per step, α = 0.5 gives an exact 2-cycle
    (factor −1) and α = 0.4 an oscillation that grows by 1.5 per step."""

    c: float
    alpha: float

    def evaluate(self, flow: float) -> tuple[float, float]:
        return self.c * flow, self.alpha * self.c


@dataclass(frozen=True)
class SquareLaw:
    """h = c·Q|Q| with its exact slope 2c|Q|: far above its root Newton halves the flow."""

    c: float

    def evaluate(self, flow: float) -> tuple[float, float]:
        return self.c * flow * abs(flow), 2.0 * self.c * abs(flow)


C = 1000.0  # s/m², test input
DELTA = 10.0  # m, R1's head above R2's (test input)


def one_link(law: Any, initial_flow: float = 0.0) -> SolverNetwork:
    """R1 (10 m) -> P1 -> R2 (0 m): one Newton link and no free node."""
    nodes = [
        SolverNode(0, "R1:port_1", "R1", "port_1", 0.0, fixed_head=DELTA),
        SolverNode(1, "R2:port_1", "R2", "port_1", 0.0, fixed_head=0.0),
    ]
    links = [SolverLink(0, "P1", LinkKind.CONNECTION, 0, 1, law, initial_flow, connection_id="P1")]
    return SolverNetwork(nodes, links, {"R1:port_1": 0, "R2:port_1": 1})


def test_a_geometric_decline_is_still_converging_and_converges() -> None:
    """α = 20: from Q₀ = 0 the error is −Q*·ρᵏ with Q* = Δ/c and ρ = 1 − 1/α = 0.95, so the k-th
    flow change is |Q_k − Q_{k−1}| = Q*·ρ^(k−1)/α and the energy residual of iterate k is
    |c·Q_k − Δ| = Δ·ρᵏ. After 100 iterations the solve has not converged (the change is still
    about 3e-6 m³/s, the residual about 0.006 m); the rule holds, with the closed form's last
    STEADY_DECLINE_ITERATIONS + 1 changes and ratio ρ, and the stop test's flow-change tolerance at
    Q_100 = Q*(1 − ρ¹⁰⁰), tolerance·Q_100 + CONTINUITY_ATOL. The energy test fails, and the
    residuals of the same iterates, Δ·ρ⁹⁰ to Δ·ρ¹⁰⁰, fall at ρ too: the decline records them, with
    the tolerance of the stop test, ENERGY_TOL + ENERGY_ROUNDOFF × the largest of the heads (Δ) and
    the loss (gga.energy_tolerances). At ρ per iteration the change reaches its tolerance after the
    least j with Q*·ρ^(99+j)/α ≤ it (247), the residual after the least j with Δ·ρ^(100+j) ≤ its own
    (260): the estimate is the larger, 260 (the flow change's alone was given before). With 1,000
    iterations it converges, and not before the residual has fallen that far."""
    alpha, tolerance = 20.0, 1e-9
    rho, q_star = 1.0 - 1.0 / alpha, DELTA / C
    net = one_link(SlopeScaledLaw(C, alpha))
    res = solve_gga(net, [NORMAL], tolerance=tolerance, max_iterations=100)
    assert not res.converged
    decline = res.still_converging
    assert decline is not None
    assert decline.limit == 100
    expected = [q_star * rho ** (k - 1) / alpha for k in range(100 - WINDOW + 1, 101)]
    assert list(decline.changes) == pytest.approx(expected, rel=1e-9)
    assert decline.ratio == pytest.approx(rho, rel=1e-9)
    stop = tolerance * q_star * (1.0 - rho**100) + CONTINUITY_ATOL
    assert decline.stop == pytest.approx(stop, rel=1e-9)
    residuals = [DELTA * rho**k for k in range(100 - WINDOW + 1, 101)]
    assert decline.energies is not None
    assert list(decline.energies) == pytest.approx(residuals, rel=1e-9)
    assert decline.energy_ratio == pytest.approx(rho, rel=1e-9)
    energy_tol = ENERGY_TOL + ENERGY_ROUNDOFF * DELTA
    assert decline.energy_tol == pytest.approx(energy_tol, rel=1e-12)
    exact_flow = math.log(stop / expected[-1]) / math.log(rho)
    exact_energy = math.log(energy_tol / residuals[-1]) / math.log(rho)
    for exact in (exact_flow, exact_energy):
        assert abs(exact - round(exact)) > 1e-3  # far from a whole number: the ceiling is sure
    flow_further, energy_further = math.ceil(exact_flow), math.ceil(exact_energy)
    assert expected[-1] * rho ** (flow_further - 1) > stop >= expected[-1] * rho**flow_further
    assert residuals[-1] * rho ** (energy_further - 1) > energy_tol
    assert energy_tol >= residuals[-1] * rho**energy_further
    assert (flow_further, energy_further) == (247, 260)
    assert decline.further == max(flow_further, energy_further)
    done = solve_gga(net, [NORMAL], tolerance=tolerance, max_iterations=1000)
    assert done.converged
    assert done.still_converging is None
    assert done.iterations >= 100 + decline.further
    # Converged, its energy residual |c·Q − Δ| is within the stop test's tolerance.
    assert abs(float(done.flows[0]) - q_star) <= energy_tol / C


def test_the_windows_are_of_the_same_iterates() -> None:
    """The flow changes and the energy residuals that ``steady_decline`` reads are aligned: the
    j-th of each belongs to the same iterate. The same solve stopped at each of the window's
    limits, 90 to 100, reports that iterate (its flows and its largest energy residual,
    ``GgaResult.max_energy``): each recorded change equals the largest difference between the
    flows reported at that limit and at the one before, and each recorded residual the largest
    residual reported at that limit, exactly (the same arithmetic on the same iterate)."""
    net = one_link(SlopeScaledLaw(C, 20.0))
    decline = solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=100).still_converging
    assert decline is not None
    assert decline.energies is not None
    limits = range(100 - WINDOW, 101)
    runs = {k: solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=k) for k in limits}
    changes = [float(np.max(np.abs(runs[k].flows - runs[k - 1].flows))) for k in limits[1:]]
    assert list(decline.changes) == changes
    assert list(decline.energies) == [runs[k].max_energy for k in limits[1:]]


@pytest.mark.parametrize("alpha", [0.5, 0.4])
def test_an_oscillation_is_not_still_converging(alpha: float) -> None:
    """α = 0.5: Q alternates between 0 and 2Q* (an exact 2-cycle, every change 2Q*); α = 0.4:
    the error grows by 1.5 per step. Neither falls, so neither is still converging."""
    res = solve_gga(
        one_link(SlopeScaledLaw(C, alpha)), [NORMAL], tolerance=1e-9, max_iterations=100
    )
    assert not res.converged
    assert res.message.startswith("not converged after 100 iterations")
    assert res.still_converging is None


def test_halving_far_from_the_root_is_not_still_converging() -> None:
    """h = c·Q|Q| from Q₀ = 10⁶·Q* (Q* = √(Δ/c)): Newton's step Q' = Q/2 + Q*²/(2Q) about
    halves the flow, so after 15 iterations every change has fallen to about half the one
    before, yet the flow is still about 30·Q* and the remaining change, estimated from the
    decline (r / (1 − r) × the last change, r ≈ 0.5), about the flow itself: not near where it
    converges. With 100 iterations it converges to Q*."""
    q_star = math.sqrt(DELTA / C)
    net = one_link(SquareLaw(C), initial_flow=1.0e6 * q_star)
    res = solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=15)
    assert not res.converged
    assert res.still_converging is None
    done = solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=100)
    assert done.converged
    assert float(done.flows[0]) == pytest.approx(q_star, rel=1e-9)


def test_a_slow_steady_decline_far_from_the_root_is_still_converging() -> None:
    """Proposal solver-limits.md §3 D2: α = 20 from Q₀ = 1000·Q* (Q* = Δ/c): the flow error is
    999·Q*·ρᵏ (ρ = 1 − 1/α = 0.95), so every ratio of the window is ρ, and at 100 iterations the
    change still to make, ρ/(1 − ρ) × the last change = 999·Q*·ρ¹⁰⁰, is that error, 0.855 of the
    flow Q₁₀₀ = Q* + 999·Q*·ρ¹⁰⁰ (derived here), far above STEADY_DECLINE_REMAINING: the slow
    contraction of a term lagged far from the root, which Newton's halving (ratios about 0.5) is
    not. Every ratio is at least STEADY_DECLINE_SLOW and the smallest at least the square of the
    largest: the rule holds. The solve converges within 1,000 iterations, once its energy
    residual c·999·Q*·ρᵏ is within its tolerance (k = 494 at ENERGY_TOL, the loss's share of the
    tolerance aside)."""
    alpha = 20.0
    rho, q_star = 1.0 - 1.0 / alpha, DELTA / C
    net = one_link(SlopeScaledLaw(C, alpha), initial_flow=1000.0 * q_star)
    res = solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=100)
    assert not res.converged
    error = 999.0 * q_star * rho**100
    assert error / (q_star + error) == pytest.approx(0.855, abs=1e-3)
    assert error / (q_star + error) > STEADY_DECLINE_REMAINING
    assert rho >= gga.STEADY_DECLINE_SLOW
    assert rho >= rho**STEADY_DECLINE_SPREAD
    decline = res.still_converging
    assert decline is not None
    assert decline.ratio == pytest.approx(rho, rel=1e-9)
    expected = [999.0 * q_star * rho ** (k - 1) / alpha for k in range(100 - WINDOW + 1, 101)]
    assert list(decline.changes) == pytest.approx(expected, rel=1e-9)
    done = solve_gga(net, [NORMAL], tolerance=1e-9, max_iterations=1000)
    assert done.converged
    energy_k = math.ceil(math.log(ENERGY_TOL / (C * 999.0 * q_star)) / math.log(rho))
    assert energy_k == 494
    # By then the flow change, 999·Q*·ρ^(k−1)/α, is within its stop, tolerance × Q* + ATOL.
    assert 999.0 * q_star * rho ** (energy_k - 1) / alpha <= 1e-9 * q_star + CONTINUITY_ATOL
    assert done.iterations == energy_k
    assert decline.further is not None
    assert abs(done.iterations - 100 - decline.further) <= 1


@pytest.mark.parametrize(
    ("ratios", "held"),
    [
        ([0.8125] * (WINDOW - 2) + [0.75], True),  # every ratio at the floor or above it
        ([0.8125] * (WINDOW - 2) + [0.7499], False),  # one below the floor (though ≥ 0.8125²)
        ([0.875] * (WINDOW - 2) + [0.765625], True),  # the smallest is the largest's square
        ([0.875] * (WINDOW - 2) + [0.7656], False),  # unsteady: below 0.875² (though ≥ the floor)
        ([0.5] * (WINDOW - 1), False),  # Newton's halving far from the root
    ],
    ids=["at-the-floor", "below-the-floor", "at-the-square", "below-the-square", "halving"],
)
def test_far_from_the_root_only_a_slow_steady_decline_holds(
    ratios: list[float], held: bool
) -> None:
    """Proposal solver-limits.md §3 D2: a window whose remaining change, estimated from its
    decline (r/(1 − r) × the last change), is far more than STEADY_DECLINE_REMAINING of the flow
    (its largest flow 1e-3 of its first change; test inputs) holds only where it falls slowly and
    steadily: every ratio at least STEADY_DECLINE_SLOW (0.75) and the smallest at least the
    square of the largest (STEADY_DECLINE_SPREAD). Each boundary from both sides, at ratios whose
    products and quotients are exact in binary (13/16, 3/4, 7/8 and 49/64); a halving window
    (ratios 0.5, the solves that diverged, STEADY_DECLINE_REMAINING) never holds there."""
    assert gga.STEADY_DECLINE_SLOW == 0.75
    changes = [1.0]
    for r in ratios:
        changes.append(changes[-1] * r)
    assert [b / a for a, b in itertools.pairwise(changes)] == ratios
    flow_scale = 1.0e-3
    largest = max(b / a for a, b in itertools.pairwise(changes))
    assert changes[-1] * largest / (1.0 - largest) > STEADY_DECLINE_REMAINING * flow_scale
    decline = steady_decline(changes, flow_scale=flow_scale, limit=100, stop=1e-15, **MET)
    assert (decline is not None) is held


# ---------------------------------------------------------- the rule on written-out sequences


def geometric(first: float, ratio: float, count: int = WINDOW) -> list[float]:
    return [first * ratio**k for k in range(count)]


MET: dict[str, Any] = {"energies": (), "energy_met": True, "energy_tol": ENERGY_TOL}
"""``steady_decline``'s energy arguments for a solve whose energy test was met at its last
iterate: the flow change alone decides, as in the tests below that give no energy residuals."""


def test_a_geometric_decline_holds() -> None:
    changes = [5.0, 7.0, *geometric(1.0e-6, 0.95)]  # only the last WINDOW count
    decline = steady_decline(changes, flow_scale=0.03, limit=40, stop=3e-11, **MET)
    assert decline is not None
    assert decline.changes == tuple(changes[-WINDOW:])
    assert decline.ratio == max(b / a for a, b in itertools.pairwise(changes[-WINDOW:]))
    assert decline.limit == 40
    assert decline.stop == 3e-11


def test_the_estimate_takes_the_largest_ratio() -> None:
    """Changes falling by 0.5 and then, over the last three iterations, by 0.6: the estimate of
    further iterations runs at 0.6, the slower rate (the least j with last·0.6ʲ ≤ stop), not at
    the faster one."""
    changes = [*geometric(1.0, 0.5, WINDOW - 3), *geometric(0.5 ** (WINDOW - 4) * 0.6, 0.6, 3)]
    stop = 1.0e-9
    decline = steady_decline(changes, flow_scale=1.0e3, limit=50, stop=stop, **MET)
    assert decline is not None
    assert decline.ratio == pytest.approx(0.6, rel=1e-12)
    last = changes[-1]
    assert last * 0.6 ** (decline.further - 1) > stop >= last * 0.6**decline.further
    assert last * 0.5 ** (decline.further - 1) <= stop  # the faster rate would need fewer


@pytest.mark.parametrize("factor", [1.0, 2.0])
def test_a_change_within_its_stop_tolerance_does_not_hold(factor: float) -> None:
    """A last change within the stop tolerance, at it or below it, with the energy test met (the
    solve failed on its continuity residual): its fall says nothing about that residual, so the
    solve is not called still converging (round 2's review, N1: such solves were found to stall
    on a residual for good). Just above it the rule holds, and the estimate is one further
    iteration."""
    changes = geometric(1.0e-6, 0.5)
    last = changes[-1]
    assert steady_decline(changes, flow_scale=1.0, limit=100, stop=factor * last, **MET) is None
    decline = steady_decline(changes, flow_scale=1.0, limit=100, stop=0.75 * last, **MET)
    assert decline is not None
    assert decline.further == 1  # last·0.5 ≤ 0.75·last < last


def test_too_few_changes_never_hold() -> None:
    """Maximum iterations 10, the schema's smallest, gives ten changes: one fewer than needed."""
    changes = geometric(1.0e-6, 0.5, WINDOW - 1)
    assert steady_decline(changes, flow_scale=1.0, limit=10, stop=1e-15, **MET) is None


@pytest.mark.parametrize(
    "changes",
    [
        [2.0e-6] * WINDOW,  # a 2-cycle, or a stall at round-off: every change the same
        [3.0e-6, 2.0e-6, 1.0e-6] * 4,  # a 3-cycle: one rise per period
        [*geometric(1.0e-6, 0.5, WINDOW - 1), 0.0],  # a change of exactly 0 that did not converge
        [*geometric(1.0e-6, 0.5, WINDOW - 1), math.nan],
        [*geometric(1.0e-6, 0.5, WINDOW - 1), 1.0e-6 * 0.5 ** (WINDOW - 2)],  # the last repeats
    ],
)
def test_no_steady_fall_does_not_hold(changes: list[float]) -> None:
    assert steady_decline(changes, flow_scale=1.0, limit=100, stop=1e-15, **MET) is None


@pytest.mark.parametrize("ratio", [0.98, 0.995, 0.9999])
def test_a_slow_fall_in_every_iteration_holds(ratio: float) -> None:
    """However slowly the change falls, a fall in each iteration is still converging (the PRV
    on a 0.05 m spool from a tank at 1,000 m falls by 0.991 to 0.993 per iteration from its
    985th to its 1,000th and converges in 1,842, beyond the schema's largest Maximum iterations,
    loose-ends.md §3 CS-3): no bound on the ratio below 1. Its estimate of further iterations is
    the least j with last·rʲ ≤ stop."""
    changes = geometric(1.0e-9, ratio)
    stop = 1.0e-12
    decline = steady_decline(changes, flow_scale=1.0, limit=100, stop=stop, **MET)
    assert decline is not None
    last, r = changes[-1], decline.ratio
    assert r == pytest.approx(ratio, rel=1e-12)
    assert last * r ** (decline.further - 1) > stop >= last * r**decline.further


def test_the_remaining_change_must_be_small_beside_the_flow() -> None:
    """Ratio 0.5: the estimated remaining change is r / (1 − r) × the last change = the last
    change. It holds with the largest flow above last / STEADY_DECLINE_REMAINING, not below."""
    changes = geometric(1.0, 0.5)
    last = changes[-1]
    held = steady_decline(
        changes, flow_scale=2.0 * last / STEADY_DECLINE_REMAINING, limit=50, stop=1e-15, **MET
    )
    assert held is not None
    left_out = steady_decline(
        changes, flow_scale=0.5 * last / STEADY_DECLINE_REMAINING, limit=50, stop=1e-15, **MET
    )
    assert left_out is None


def test_a_decline_towards_a_floor_does_not_hold() -> None:
    """d_k = A + B·μᵏ (μ = 0.5) falls every iteration towards A, not 0: with B·μ¹⁰ = 0.05·A the
    last ratio is (1 + 0.05)/(1 + 0.1) ≈ 0.955, a fall, and Aitken's Δ² from d₀, d₅ and d₁₀
    gives A exactly, 1/1.05 of the last change, above STEADY_DECLINE_FLOOR: the rule does not
    hold, though the flows are large enough for the remaining-change test. The same decline
    towards 0 (A = 0) holds."""
    a, mu = 1.0e-9, 0.5
    b = 0.05 * a / mu**10
    towards_floor = [a + b * mu**k for k in range(WINDOW)]
    rises = [y / x for x, y in itertools.pairwise(towards_floor)]
    assert max(rises) < 1.0
    assert a / towards_floor[-1] > STEADY_DECLINE_FLOOR
    assert steady_decline(towards_floor, flow_scale=1.0, limit=100, stop=1e-15, **MET) is None
    towards_zero = [b * mu**k for k in range(WINDOW)]
    assert steady_decline(towards_zero, flow_scale=1.0, limit=100, stop=1e-15, **MET) is not None


def test_a_decline_that_speeds_up_holds_with_no_estimate() -> None:
    """A quadratic decline (each change, divided by 0.1 m³/s, the square of the one before,
    d_k = 0.1·0.9^(2^k), the last 0.1·0.9^1024 ≈ 1.4e-48 m³/s, above the stop of 1e-60): Aitken's
    Δ² from d₀, d₅ and d₁₀ gives a floor below 0 (d₀·d₁₀ < d₅²), so it holds. Its ratios
    0.9^(2^k) run from 0.9 down to 0.9^512, far below 0.9², so its rate is not steady and the
    words estimate nothing."""
    changes = [0.1 * 0.9 ** (2**k) for k in range(WINDOW)]
    assert changes[-1] > 1e-60
    decline = steady_decline(changes, flow_scale=1.0, limit=100, stop=1e-60, **MET)
    assert decline is not None
    assert decline.further is None


def test_an_unsteady_rate_gives_no_estimate() -> None:
    """Changes that halve for eight iterations and then fall to 0.35 and to 0.992 of the one
    before (the shape of round 2's review B2, fuzz seed 1289 at Maximum iterations 12, which
    needed 2 more iterations): the rule holds, but the largest ratio 0.992 would estimate about
    1,684 further iterations from 1.74e-5 m³/s to 2.33e-11 m³/s, and the smallest, 0.35, about
    13: the rate is not steady (0.35 < 0.992²), and there is no estimate."""
    halving = geometric(0.0128, 0.5, WINDOW - 2)
    changes = [*halving, halving[-1] * 0.35, halving[-1] * 0.35 * 0.992]
    stop = 2.33e-11
    decline = steady_decline(changes, flow_scale=0.05, limit=12, stop=stop, **MET)
    assert decline is not None
    assert decline.ratio == pytest.approx(0.992, rel=1e-12)
    assert min(b / a for a, b in itertools.pairwise(changes)) < decline.ratio**2
    assert decline.further is None


@pytest.mark.parametrize(("least", "steady"), [(0.8101, True), (0.8099, False)])
def test_the_rate_is_steady_where_the_least_ratio_is_at_least_the_square_of_the_largest(
    least: float, steady: bool
) -> None:
    """Ratios 0.9 and, once, ``least``: steady (an estimate) where least ≥ 0.9² = 0.81, so
    that the iterations at the two rates, ln(stop/last)/ln r, agree within a factor of
    STEADY_DECLINE_SPREAD = 2 (ln 0.81 = 2 ln 0.9); not steady below. Just above and just below
    0.81 (test inputs). Where steady, the estimate takes the largest ratio, 0.9."""
    assert STEADY_DECLINE_SPREAD == 2.0
    changes = [*geometric(1.0e-6, 0.9, WINDOW - 1)]
    changes.append(changes[-1] * least)
    stop = 1.0e-12
    decline = steady_decline(changes, flow_scale=1.0, limit=100, stop=stop, **MET)
    assert decline is not None
    ratios = [b / a for a, b in itertools.pairwise(changes)]
    assert (min(ratios) >= max(ratios) ** 2) is steady
    if steady:
        last, r = changes[-1], decline.ratio
        assert r == pytest.approx(0.9, rel=1e-12)
        assert decline.further is not None
        assert last * r ** (decline.further - 1) > stop >= last * r**decline.further
    else:
        assert decline.further is None


# ------------------------------------------------------------------------- the energy residual


def falls(first: float, ratio: float) -> list[float]:
    """A window of residuals falling at ``ratio`` (test inputs)."""
    return geometric(first, ratio)


def failed_energy(energies: list[float], energy_tol: float = 1.0e-7) -> dict[str, Any]:
    """``steady_decline``'s energy arguments for a solve whose energy test failed at its last
    iterate, its largest residual of each iteration ``energies`` (m), the tolerance of its link
    ``energy_tol`` (m; test inputs)."""
    return {"energies": energies, "energy_met": False, "energy_tol": energy_tol}


@pytest.mark.parametrize(
    "energies",
    [
        [6.12e-5] * WINDOW,  # a stall at round-off: one residual repeated
        [1.0e-6 * (1.0 + 20.0 * 0.5**k) for k in range(WINDOW)],  # towards a floor of 1e-6 m
        [*falls(1.0e-3, 0.5)[:-1], 2.0e-3],  # the last rises
        [*falls(1.0e-3, 0.5)[:-1], 0.0],
        falls(1.0e-3, 0.5)[:-1],  # too few
    ],
)
def test_within_its_stop_with_a_residual_not_falling_steadily_does_not_hold(
    energies: list[float],
) -> None:
    """The flow change has fallen to within its stop tolerance and the energy test failed, but
    the largest energy residual does not fall steadily (test inputs): repeated (the round-off
    stall of round 2's review, fuzz seed 898 at 22: 6.12e-5 m twice), falling towards a floor
    (Aitken's Δ² gives 1e-6 m, 0.98 of the last residual, above STEADY_DECLINE_FLOOR), rising at
    the last, a residual of 0 or one too few. The solve failed on a residual that does not fall
    steadily: the rule does not hold, as where the energy test is met."""
    changes = geometric(1.0e-6, 0.5)
    stop = 2.0 * changes[-1]
    assert steady_decline(changes, 1.0, 150, stop, **failed_energy(energies)) is None
    # The same flow changes beside a residual falling steadily hold (the test below).
    assert steady_decline(changes, 1.0, 150, stop, **failed_energy(falls(1.0e-3, 0.5))) is not None


def test_within_its_stop_a_residual_falling_at_an_unsteady_rate_does_not_count() -> None:
    """The energy residual of fuzz seed 2909's inner solve at Maximum iterations 16 (measured in the
    samples of ``gga.steady_decline``; test inputs written out here): it falls in each iteration, to
    0.161, 0.114 … 0.0432, 0.0765 and then 0.393 of the one before, and Aitken's Δ² from its first,
    middle and last values points to zero, but its smallest ratio is below the square of its largest
    (STEADY_DECLINE_SPREAD); that solve then stalls at round-off above its tolerance and never
    converges. Beside a flow change within its stop tolerance the fall does not count: the rule does
    not hold. Beside one above its stop the rule holds, as for the flow change alone; the decline
    records the residuals, and there is no estimate (the residual's is not available)."""
    ratios = [0.161, 0.114, 0.104, 0.0988, 0.093, 0.085, 0.0716, 0.0432, 0.0765, 0.393]
    energies = [3.62e7]
    for r in ratios:
        energies.append(energies[-1] * r)
    assert min(ratios) < max(ratios) ** STEADY_DECLINE_SPREAD
    first, middle, last = energies[0], energies[WINDOW // 2], energies[-1]
    assert (first * last - middle**2) / (first - 2.0 * middle + last) < 0.0  # no floor
    changes, energy_tol = geometric(1.0e-6, 0.5), 2.56e-6
    within = steady_decline(
        changes, 1.0, 16, 2.0 * changes[-1], **failed_energy(energies, energy_tol)
    )
    assert within is None
    above = steady_decline(changes, 1.0, 16, 1.0e-12, **failed_energy(energies, energy_tol))
    assert above is not None
    assert above.energies == pytest.approx(energies, rel=1e-12)
    assert above.further is None


def test_within_its_stop_with_a_residual_falling_steadily_holds() -> None:
    """The flow change within its stop tolerance and the energy residual falling by 0.95 in each
    iteration from 1e-3 m (test inputs; the 0.3 m spool at a loose Tolerance, round 3's review
    F1): the rule holds, the decline records the residuals, and the estimate is the energy
    residual's alone, the least j with last·0.95ʲ ≤ its tolerance."""
    changes = geometric(1.0e-6, 0.5)
    energies = falls(1.0e-3, 0.95)
    stop, energy_tol = 2.0 * changes[-1], 1.0e-7
    decline = steady_decline(changes, 1.0, 150, stop, **failed_energy(energies, energy_tol))
    assert decline is not None
    assert decline.energies == tuple(energies)
    assert decline.energy_ratio == max(b / a for a, b in itertools.pairwise(energies))
    assert decline.energy_tol == energy_tol
    last, r = energies[-1], decline.energy_ratio
    assert decline.further is not None
    assert last * r ** (decline.further - 1) > energy_tol >= last * r**decline.further


def test_both_outside_the_estimate_is_the_larger() -> None:
    """Both outside their tolerances (test inputs): the flow change falling by 0.5 to 9.77e-10
    m³/s needs 10 further iterations to its stop of 1e-12 m³/s. With the energy residual falling
    by 0.8 to 1.07e-4 m it needs 32 to its tolerance of 1e-7 m, and the estimate is 32; falling
    by 0.5 to 9.77e-7 m, 4, and the estimate is 10: the larger of the two each time."""
    changes = geometric(1.0e-6, 0.5)
    flow = math.ceil(math.log(1.0e-12 / changes[-1]) / math.log(0.5))
    assert flow == 10
    for ratio, energy in ((0.8, 32), (0.5, 4)):
        energies = falls(1.0e-3, ratio)
        assert math.ceil(math.log(1.0e-7 / energies[-1]) / math.log(ratio)) == energy
        decline = steady_decline(changes, 1.0, 100, 1.0e-12, **failed_energy(energies))
        assert decline is not None
        assert decline.energy_ratio == pytest.approx(ratio, rel=1e-12)
        assert decline.further == max(flow, energy)


def test_a_residual_not_falling_steadily_beside_a_flow_change_above_its_stop() -> None:
    """The flow change above its stop tolerance and falling steadily; the energy test failed and its
    residual does not fall steadily (test inputs: it repeats). The rule holds, as on the flow change
    alone (it is still outside its tolerance), but the energy residual's estimate is needed and not
    available: no estimate, and no energy decline recorded."""
    changes = geometric(1.0e-6, 0.5)
    decline = steady_decline(changes, 1.0, 100, 1.0e-12, **failed_energy([6.12e-5] * WINDOW))
    assert decline is not None
    assert decline.further is None
    assert decline.energies is None
    assert decline.energy_ratio is None
    assert decline.energy_tol is None
    met = steady_decline(changes, 1.0, 100, 1.0e-12, **MET)  # the energy test met instead
    assert met is not None
    assert met.further == 10  # the flow change's estimate alone


@pytest.mark.parametrize("last", [9.97e-7, 9.54e-7], ids=["at-its-tolerance", "below-it"])
def test_a_largest_residual_within_its_own_tolerance_says_nothing(last: float) -> None:
    """The energy test failed at the last iterate, but the largest residual is within its own
    link's tolerance, 9.97e-7 m, while another link's smaller residual fails its own (round 4's
    review of CS-3, G2: two spools at heads near 1e9 m, whose links' tolerances differ; test inputs
    written out here, the residual falling by 0.85 to ``last``, at and below that tolerance). Its
    window says nothing of the link that fails, and words on it said that the residual "would
    reach its tolerance (9.97e-07 m) in about 1 further iteration" below it: it counts neither in
    the fourth test nor in the estimate. Within its stop the rule does not hold; above its stop it
    holds on the flow change, with no energy decline and no estimate. Just above its tolerance
    the same fall counts (the estimate 1: ln(1/1.01)/ln 0.85 = 0.061)."""
    energy_tol = 9.97e-7
    energies = [last / 0.85 ** (WINDOW - 1 - k) for k in range(WINDOW)]
    assert energies[-1] == last <= energy_tol
    changes = geometric(1.0e-6, 0.5)
    args = failed_energy(energies, energy_tol)
    assert steady_decline(changes, 1.0, 64, 2.0 * changes[-1], **args) is None
    above = steady_decline(changes, 1.0, 64, 1.0e-12, **args)
    assert above is not None
    assert (above.energies, above.energy_ratio, above.energy_tol) == (None, None, None)
    assert above.further is None
    over = [v * 1.01 * energy_tol / last for v in energies]
    assert over[-1] > energy_tol
    within = steady_decline(changes, 1.0, 64, 2.0 * changes[-1], **failed_energy(over, energy_tol))
    assert within is not None
    assert within.energies == tuple(over)
    assert within.further == 1


def two_links() -> SolverNetwork:
    """Two independent links, each between two fixed heads (test inputs): A from 1e9 + 10 m to
    1e9 m, h = c·Q reporting the slope 20·c (its flow error contracting by 0.95 per step,
    ``SlopeScaledLaw``); B from 1.2 m to 0 m, the slope 25·c (0.96 per step). Their energy
    tolerances differ by heads (ENERGY_ROUNDOFF): A's is about 9.88e-7 m, B's about 1e-7 m."""
    nodes = [
        SolverNode(0, "R1:port_1", "R1", "port_1", 0.0, fixed_head=1e9 + 10.0),
        SolverNode(1, "R2:port_1", "R2", "port_1", 0.0, fixed_head=1e9),
        SolverNode(2, "R3:port_1", "R3", "port_1", 0.0, fixed_head=1.2),
        SolverNode(3, "R4:port_1", "R4", "port_1", 0.0, fixed_head=0.0),
    ]
    links = [
        SolverLink(0, "A", LinkKind.CONNECTION, 0, 1, SlopeScaledLaw(C, 20.0), connection_id="A"),
        SolverLink(1, "B", LinkKind.CONNECTION, 2, 3, SlopeScaledLaw(C, 25.0), connection_id="B"),
    ]
    return SolverNetwork(nodes, links, {node.key: node.index for node in nodes})


@pytest.mark.parametrize(
    ("tolerance", "held"), [(1.0e-5, True), (1.0e-3, False)], ids=["above-its-stop", "within-it"]
)
def test_no_estimate_where_another_link_is_farther_outside_its_tolerance(
    tolerance: float, held: bool
) -> None:
    """Proposal solver-limits.md §3 D3, ``two_links`` stopped at 100 iterations: A's energy
    residual, 10·0.95¹⁰⁰ m, is the largest, about 6.0e4 times its tolerance (1e-7 + 4ε(1e9 + 10)
    m); B's, 1.2·0.96¹⁰⁰ m, about 2.0e5 times its own (1e-7 + 4ε·1.2 m), is farther outside its
    tolerance, and at 0.96 per iteration needs 300 more (derived here), where A's window would
    say 215: an estimate from the largest residual's window would rest on the wrong link, and
    none is given. The solve converges at exactly 100 + 300. At Tolerance 1e-5 the flow change
    (A's, 5e-4·0.95⁹⁹ m³/s) is above its stop (1e-5 × 0.01 m³/s + CONTINUITY_ATOL): the rule
    holds on it, with the largest residual's decline and no estimate. At Tolerance 1e-3 it is
    within its stop, and the energy residual alone carried the fourth test, which now has no
    estimate to rest on: the rule does not hold (the price, as G2 of loose-ends.md §3: such a
    solve gets the older words)."""
    net = two_links()
    res = solve_gga(net, [NORMAL, NORMAL], tolerance=tolerance, max_iterations=100)
    assert not res.converged
    residual_a, residual_b = 10.0 * 0.95**100, 1.2 * 0.96**100
    tol_a = ENERGY_TOL + ENERGY_ROUNDOFF * (1e9 + 10.0)
    tol_b = ENERGY_TOL + ENERGY_ROUNDOFF * 1.2
    assert residual_a > residual_b  # A's is the largest ...
    assert residual_b / tol_b > residual_a / tol_a  # ... B farther outside its own tolerance
    assert res.max_energy == pytest.approx(residual_a, rel=1e-6)
    need_a = math.ceil(math.log(tol_a / residual_a) / math.log(0.95))
    need_b = math.ceil(math.log(tol_b / residual_b) / math.log(0.96))
    assert (need_a, need_b) == (215, 300)
    flow_change = 0.01 / 20.0 * 0.95**99  # A's, the largest
    assert (flow_change > tolerance * 0.01 + CONTINUITY_ATOL) is held
    decline = res.still_converging
    if held:
        assert decline is not None
        assert decline.further is None
        assert decline.energies is not None  # the largest residual's decline, as it fell
        assert decline.energies[-1] == pytest.approx(residual_a, rel=1e-6)
    else:
        assert decline is None
    done = solve_gga(net, [NORMAL, NORMAL], tolerance=tolerance, max_iterations=1000)
    assert done.converged
    assert done.iterations == 100 + need_b


def one_ulp_apart() -> tuple[float, float]:
    """A target and a value one unit in the last place above it whose logarithms are equal
    (``math.log`` rounds both to one double): found from 1e-7 upwards."""
    target = 1.0e-7
    while math.log(math.nextafter(target, 1.0)) != math.log(target):
        target = math.nextafter(target, 1.0)
    return target, math.nextafter(target, 1.0)


def test_the_estimate_is_never_zero() -> None:
    """A last value one unit in the last place above its tolerance, where ln(target / last) computed
    as ln(target) − ln(last) is exactly 0: the estimate is 1, not 0 (round 3's review, the prover's
    nit: the words could read "about 0 further iterations"), for the flow change and for the energy
    residual alike."""
    target, value = one_ulp_apart()
    assert value > target
    assert math.log(target) - math.log(value) == 0.0
    changes = [value * 2.0 ** (WINDOW - 1 - k) for k in range(WINDOW)]  # halving to ``value``
    decline = steady_decline(changes, 1.0, 100, target, **MET)
    assert decline is not None
    assert decline.further == 1
    energies = [value * 2.0 ** (WINDOW - 1 - k) for k in range(WINDOW)]
    flow = geometric(1.0e-6, 0.5)  # within its stop of 1 m³/s
    decline = steady_decline(flow, 1.0, 150, 1.0, **failed_energy(energies, target))
    assert decline is not None
    assert decline.further == 1


LOOSE = 1.45e-4
"""A loose Tolerance (test input; the Settings dialog allows up to 1e-3), round 3's review F1.
At it the 0.3 m spool's largest flow change is just above its stop tolerance at 100 iterations
(5.08e-6 against 4.91e-6 m³/s) and within it from 101 on, while its largest energy residual,
0.000284 m at 100, has far to fall to its tolerance, 1e-7 m: the energy residual decides when
the solve stops."""


def still_converging_solves(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    *,
    again_limit: int = MAX_ITERATIONS_ALLOWED,
) -> tuple[str, list[tuple[SteadyDecline, gga.GgaResult]]]:
    """The message of ``project``, and each of its inner solves that stopped at its limit still
    converging, with the same inner solve from the same start at ``again_limit`` iterations (the
    schema's largest Maximum iterations unless given: the ground truth of its estimate)."""
    found: list[tuple[SteadyDecline, gga.GgaResult]] = []
    real = status.solve_gga

    def spy(network: Any, states: Any, **kwargs: Any) -> gga.GgaResult:
        def run(limit: int) -> gga.GgaResult:
            start = kwargs.get("initial_flows")
            again = {**kwargs, "max_iterations": limit}
            again["initial_flows"] = None if start is None else start.copy()
            return real(network, states, **again)

        result = run(kwargs["max_iterations"])
        if result.still_converging is not None:
            found.append((result.still_converging, run(again_limit)))
        return result

    monkeypatch.setattr(status, "solve_gga", spy)
    return not_converged_message(solve_project(project)), found


def energy_estimate(decline: SteadyDecline) -> int:
    """⌈ln(tolerance / last) / ln r⌉ of the decline's energy residuals, at least 1."""
    assert decline.energies is not None
    assert decline.energy_ratio is not None
    assert decline.energy_tol is not None
    exact = math.log(decline.energy_tol / decline.energies[-1]) / math.log(decline.energy_ratio)
    return max(1, math.ceil(exact))


def test_at_a_loose_tolerance_the_energy_residual_leads_the_estimate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 3's review, F1 (a): the 0.3 m spool at Tolerance LOOSE, 100 iterations. Both are
    outside their tolerances; the flow change alone would need 1 further iteration, and the words
    said "about 1". Its energy residual falls by about 0.9515 per iteration from 0.000284 m to
    its 1e-7 m: about 161. The words give both declines and the larger estimate, for those two;
    the same inner solve from the same start converges that many iterations later, within one."""
    message, found = still_converging_solves(prv_spool(0.3, tolerance=LOOSE), monkeypatch)
    [(decline, again)] = found
    words = still_words(message)
    assert words["limit"] == "100"
    assert words["state"] == "of this state "
    assert words["within"] is None
    assert decline.changes[-1] > decline.stop
    flow = math.ceil(math.log(decline.stop / decline.changes[-1]) / math.log(decline.ratio))
    assert flow == 1
    assert decline.further == energy_estimate(decline) > 150
    assert words["kind"] == "both"
    assert words["further"] == str(decline.further)
    assert words["stop"] == f"{decline.stop:.3g}" == "4.91e-06"
    assert words["tol"] == "1e-07"
    assert words["elast"] == words["de"] == "0.000284"
    assert decline.energies is not None
    assert words["eratio"] == status._below_one(status._largest_ratio(decline.energies))
    assert words["tail"] == f"{BACK}, and {RAISE}"
    assert again.converged
    assert abs(again.iterations - 100 - decline.further) <= 1


@pytest.mark.parametrize("limit", [101, 150, 260])
def test_at_a_loose_tolerance_a_flow_change_within_its_stop_still_converges(
    limit: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 3's review, F1 (b): the same spool at Maximum iterations 101 to 260. Its flow change is
    within its stop tolerance, and the words said that the status and branch-loss updates keep
    returning to this state, with no raise, though its energy residual keeps falling at the same
    rate until the solve converges at 261. The words say that the flow change is within its stop
    tolerance, give the residual's decline and its estimate alone, and suggest a raise; the same
    inner solve converges that many iterations later, within one."""
    message, found = still_converging_solves(
        prv_spool(0.3, tolerance=LOOSE, max_iterations=limit), monkeypatch
    )
    assert "keep returning" not in message
    [(decline, again)] = found
    words = still_words(message)
    assert words["limit"] == str(limit)
    assert words["state"] == "of this state "
    assert decline.changes[-1] <= decline.stop
    assert words["within"] == f"{decline.stop:.3g}"
    assert decline.further == energy_estimate(decline)
    assert words["kind"] == "energy"
    assert words["further"] == str(decline.further)
    assert words["tol"] == "1e-07"
    assert words["elast"] == words["de"]
    assert words["tail"] == f"{BACK}, and {RAISE}"
    assert again.converged
    assert abs(again.iterations - limit - decline.further) <= 1


def three_digits(text: str, rounding: str) -> str:
    """A printed number rounded to three significant digits by ``rounding``, in exact decimal,
    and printed as the message's first part prints its values (``:.3g``)."""
    exact = Decimal(text)
    rounded = exact.quantize(Decimal(1).scaleb(exact.adjusted() - 2), rounding=rounding)
    return f"{float(rounded):.3g}"


@pytest.mark.parametrize(
    ("spool", "tolerance", "limit", "kind"),
    [(0.3048, 1.0e-3, 256, "energy"), (0.3146, 1.0e-9, 325, "flow")],
    ids=["energy-alone-at-1e-3", "flow-alone-at-1e-9"],
)
def test_a_last_value_the_words_say_would_reach_its_tolerance_prints_above_it(
    spool: float, tolerance: float, limit: int, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 5's review of CS-3, B1: the spool at 0.3048 m, Tolerance 1e-3 and Maximum iterations
    256, and at 0.3146 m, 1e-9 and 325 (test inputs found by its scan of spool lengths), stops
    with a last value just above its tolerance: its energy residual against its link's, its flow
    change against its stop tolerance. At three significant digits the two read the same, and the
    words said that the value would reach that tolerance in about 1 further iteration, where the
    stop test (≤) reads a value equal to its tolerance as within it. The words print the two with
    the fewest more digits that tell them apart and keep the words' print of the value rounding,
    half up and half even alike, to the message's first part, which keeps its three digits
    (``status._apart``; round 6's review of CS-3, N1: the flow change printed 3.315e-11 beside the
    first part's 3.31e-11), the value above its tolerance. The same inner solve converges 1
    iteration later."""
    project = prv_spool(spool, tolerance=tolerance, max_iterations=limit)
    message, found = still_converging_solves(project, monkeypatch)
    [(decline, again)] = found
    words = still_words(message)
    assert words["state"] == "of this state "
    assert words["kind"] == kind
    assert words["further"] == "1"
    if kind == "energy":
        assert decline.energies is not None
        assert decline.energy_tol is not None
        last, tol = decline.energies[-1], decline.energy_tol
        shown, headline = (words["elast"], words["tol"]), words["de"]
    else:
        last, tol = decline.changes[-1], decline.stop
        shown, headline = (words["last"], words["stop"]), words["dq"]
    assert last > tol
    assert f"{last:.3g}" == f"{tol:.3g}" == headline  # the case: the same at three digits
    assert shown == status._apart(last, tol)
    assert float(str(shown[0])) > float(str(shown[1]))
    assert three_digits(str(shown[0]), ROUND_HALF_UP) == headline
    assert three_digits(str(shown[0]), ROUND_HALF_EVEN) == headline
    assert again.converged
    assert again.iterations == limit + 1


# ------------------------------------------------------------- the outer loop's other endings


def slow_pipe(max_iterations: int, check: str | None = None) -> status.OuterLoopResult:
    """R1 (10 m) -> P1 -> R2 (0 m), no control and no branch, with P1's law replaced by the
    slope-scaled h = c·Q (α = 20, from Q₀ = 0): the outer loop's one inner solve contracts by
    ρ = 0.95 per iteration (``SlopeScaledLaw``). With ``check``, a line of its own beside it, R3
    (1 m) -> C1 (10 m) -> check valve CV with that status -> C2 (10 m) -> R4 (0 m) (test inputs):
    with CV 'active' the network has an element whose status its rule decides, 'locked_open'
    none; its Newton steps converge long before P1's, so the inner solve's decline is P1's."""
    comps, conns = two_reservoirs(h1=DELTA, h2=0.0)
    if check is not None:
        comps += [
            reservoir("R3", level=1.0),
            valve("CV", "check", status=check),
            reservoir("R4", level=0.0),
        ]
        conns += [
            connection("C1", ("R3", "port_1"), ("CV", "inlet"), length=10.0),
            connection("C2", ("CV", "outlet"), ("R4", "port_1"), length=10.0),
        ]
    project = make_project(comps, conns, fluid=custom_fluid(RHO, MU))
    built = build_network(project, fluid_properties(project.fluid))
    [link] = [k for k in built.network.links if k.connection_id == "P1"]
    link.law = SlopeScaledLaw(C, 20.0)
    link.initial_flow = 0.0
    return status.run_outer_loop(built, tolerance=1e-9, max_iterations=max_iterations)


@pytest.mark.parametrize(
    ("check", "ruled"),
    [(None, False), ("locked_open", False), ("active", True)],
    ids=["no-status-element", "a-status-the-user-fixed", "a-status-its-rule-decides"],
)
def test_with_no_active_control_a_solve_still_converging_says_so(
    check: str | None, ruled: bool
) -> None:
    """The outer loop ends on a failed inner solve with no control to take out of its active
    state: before, its message was the inner solve's alone. Stopped at Maximum iterations 100
    while still converging, it now says so, with the decline, the estimate of further
    iterations and a suggestion to raise Maximum iterations, without words on status updates
    (there are none). With 1,000 iterations the same network converges. Where the network has an
    element whose status its rule decides (``slow_pipe``'s check valve, active), only the solve
    in the statuses reached is known to be converging, and once it converges the status rules
    may change those statuses (proposal solver-limits.md §3 D4b: assigned-flow fuzz seeds that
    converge at no higher limit): the words say both. With none (no such element, or a status
    the user fixed) and no crane-model branch (``slow_pipe`` has none) they are as before, word
    for word."""
    outer = slow_pipe(100, check)
    assert not outer.converged
    decline = outer.gga.still_converging
    assert decline is not None
    message = outer.message
    solve = "the solve in the statuses reached" if ruled else "the solve"
    assert message.startswith(f"{outer.gga.message}; {solve} was still converging")
    found = still_words(message)
    # "the solve" or "the solve in the statuses reached", not "the solve of this state"
    assert found["state"] == ("in the statuses reached " if ruled else None)
    assert found["limit"] == "100"
    assert int(found["further"]) == decline.further
    assert 0 < decline.further <= MAX_ITERATIONS_ALLOWED - 100
    assert found["kind"] == "both"  # its energy residual, Δ·ρ¹⁰⁰, is above its tolerance too
    assert found["tail"] == (RAISE_RULED if ruled else RAISE)
    assert "keep returning" not in message
    assert "lead back" not in message
    done = slow_pipe(MAX_ITERATIONS_ALLOWED, check)
    assert done.converged
    assert done.inner_iterations >= 100 + decline.further


def test_with_no_active_control_the_words_name_the_statuses_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Proposal solver-limits.md §3 D4b: assigned-flow fuzz seed 20297 (tests/differential,
    a network of pumps, check, control and isolation valves and assigned flows) at Maximum
    iterations 11 ends with no control active on an inner solve still converging. That inner
    solve converges from the same start with more iterations; the project does not: once it
    converges the status rules change those statuses, and at 13 the project ends with no steady
    state carrying the assigned flows (measured on 1.6.6: so at every limit from 13 to 1,000).
    The words say that the solve in the statuses reached was still converging, and that the
    status rules may change those statuses after it converges."""
    project = generate(20297, ASSIGNED_FLOW)
    eleven = with_solver_options(project, {"max_iterations": 11})
    message, found = still_converging_solves(eleven, monkeypatch)
    words = still_words(message)
    assert words["limit"] == "11"
    assert words["state"] == "in the statuses reached "
    assert words["tail"] == RAISE_RULED
    assert found
    decline, again = found[-1]  # the last inner solve, whose decline the words give
    assert words["first"] == f"{decline.changes[0]:.3g}"
    assert again.converged
    later = solve_project(with_solver_options(project, {"max_iterations": 13}))
    assert not later.converged
    assert "so no steady state carries their flows" in later.convergence.message


def crane_branch_line(kind: str, max_iterations: int, check: str | None = None) -> Project:
    """``test_m3_solve``'s ``wye_network`` (R1 and R2 at 10 m) or ``tee_network`` (R1 at 20 m,
    R2 at 10 m) with R3 at 1,000 m (test inputs; the review of slice D, finding
    D4b-branch-updates): a crane-model wye or tee W, whose losses the outer loop updates, and no
    control. From R3 the first inner solve (W an ideal junction) starts far from its root and
    halves its flow change each iteration. With ``check``, ``slow_pipe``'s line beside it, R4
    (1 m) -> C1 (10 m) -> check valve CV with that status -> C2 (10 m) -> R5 (0 m): with CV
    'active' the network has an element whose status its rule decides, 'locked_open' none."""
    if kind == "wye":
        comps = [reservoir("R1", level=10.0), wye("W")]
        ports = ("inlet", "outlet_1", "outlet_2")
    else:
        comps = [reservoir("R1", level=20.0), tee("W", loss_model="crane")]
        ports = ("run_inlet", "run_outlet", "branch")
    comps += [reservoir("R2", level=10.0), reservoir("R3", level=1000.0)]
    conns = [
        connection("L1", ("R1", "port_1"), ("W", ports[0]), length=50.0, diameter=DR),
        connection("L2", ("W", ports[1]), ("R2", "port_1"), length=30.0, diameter=DR),
        connection("L3", ("W", ports[2]), ("R3", "port_1"), length=20.0, diameter=DB),
    ]
    if check is not None:
        comps += [
            reservoir("R4", level=1.0),
            valve("CV", "check", status=check),
            reservoir("R5", level=0.0),
        ]
        conns += [
            connection("C1", ("R4", "port_1"), ("CV", "inlet"), length=10.0),
            connection("C2", ("CV", "outlet"), ("R5", "port_1"), length=10.0),
        ]
    return make_project(comps, conns, max_iterations=max_iterations)


UNSUPPORTED_AT_W = "unsupported branch flow pattern at W: no cited loss correlation (design §5.4)"


@pytest.mark.parametrize(
    ("check", "state", "advice"),
    [
        (None, "in the branch losses reached ", RAISE_LOSSES),
        ("locked_open", "in the branch losses reached ", RAISE_LOSSES),
        ("active", "in the statuses and branch losses reached ", RAISE_BOTH),
    ],
    ids=["no-status-element", "a-status-the-user-fixed", "a-status-its-rule-decides"],
)
def test_with_no_active_control_the_words_name_the_branch_losses_reached(
    check: str | None, state: str, advice: str
) -> None:
    """The review of slice D, finding D4b-branch-updates: the crane-model wye of
    ``crane_branch_line`` at Maximum iterations 11 ends with no control active on its first
    inner solve, still converging. With 12 or more that solve converges, and the outer loop's
    branch-loss update then finds W's flow pattern outside Crane's data: the solve ends with
    UNSUPPORTED_FLOW_PATTERN, in two outer iterations, at every limit up to the largest
    (measured at each limit from 12 to 1,000, with each ``check``). So only the solve in the
    branch losses reached is known to be converging, and the words say so, and that once it
    converges the branch-loss updates may change those losses; with a status its rule decides
    beside them (CV active), the statuses and branch losses reached, and that the status and
    branch-loss updates may change them. A status the user fixed counts as none (``_ruled``)."""
    result = solve_project(crane_branch_line("wye", 11, check))
    found = still_words(not_converged_message(result))
    assert found["limit"] == "11"
    assert found["state"] == state
    assert found["tail"] == advice
    assert "keep returning" not in result.convergence.message
    assert "lead back" not in result.convergence.message
    assert result.convergence.outer_iterations == 1  # the first state's solve: W ideal
    # The words' premise: no higher limit lets the solve converge.
    for limit in (12, 100, MAX_ITERATIONS_ALLOWED):
        later = solve_project(crane_branch_line("wye", limit, check))
        assert not later.converged
        assert later.convergence.message == UNSUPPORTED_AT_W
        unsupported = [f.component_id for f in later.flags if f.code == "UNSUPPORTED_FLOW_PATTERN"]
        assert unsupported == ["W"]
        assert [f.code for f in later.flags if f.code == "NOT_CONVERGED"] == ["NOT_CONVERGED"]
        assert later.convergence.outer_iterations == 2


def test_the_branch_losses_reached_can_change_once_the_solve_converges() -> None:
    """The other side of the same words: the crane-model tee of ``crane_branch_line`` at Maximum
    iterations 11 ends as the wye does, on its first inner solve, and the words name the branch
    losses reached. With 12 or more the project converges, in more than one outer iteration: once
    the solve the words describe converged, the branch-loss updates changed W's losses, as the
    words say they may (measured: 3 outer iterations at each limit from 12 to 1,000)."""
    result = solve_project(crane_branch_line("tee", 11))
    found = still_words(not_converged_message(result))
    assert found["limit"] == "11"
    assert found["state"] == "in the branch losses reached "
    assert found["tail"] == RAISE_LOSSES
    assert result.convergence.outer_iterations == 1
    for limit in (12, MAX_ITERATIONS_ALLOWED):
        later = solve_project(crane_branch_line("tee", limit))
        assert later.converged
        assert later.convergence.outer_iterations > 1


def pumped_wye(max_iterations: int) -> Project:
    """``crane_branch_line``'s wye with pump PU (``test_m3_solve``'s curve) between R1 and W's
    inlet: R1 (10 m) -> L0 (5 m) -> PU -> L1 (50 m) -> W (test inputs)."""
    comps = [
        reservoir("R1", level=10.0),
        pump(),
        wye("W"),
        reservoir("R2", level=10.0),
        reservoir("R3", level=1000.0),
    ]
    conns = [
        connection("L0", ("R1", "port_1"), ("PU", "suction"), length=5.0, diameter=DR),
        connection("L1", ("PU", "discharge"), ("W", "inlet"), length=50.0, diameter=DR),
        connection("L2", ("W", "outlet_1"), ("R2", "port_1"), length=30.0, diameter=DR),
        connection("L3", ("W", "outlet_2"), ("R3", "port_1"), length=20.0, diameter=DB),
    ]
    return make_project(comps, conns, pump_library=[pump_curve()], max_iterations=max_iterations)


def test_a_system_curve_point_names_the_branch_losses_reached() -> None:
    """The same words at a system-curve point (the outer loop's one exit with no control active,
    ``status._outer_loop``; the review of slice D, finding D4b-branch-updates): PU's system curve
    through the crane wye at Maximum iterations 11 stops at every point on its first inner
    solve, still converging. PU is a fixed flow there (no status rule), so the words name the
    branch losses reached alone; at 12 every point converges, once the branch-loss updates have
    changed the wye's losses (measured)."""
    curve = system_curve(pumped_wye(11), "PU", num_points=5)
    assert len(curve.points) == 5
    for point in curve.points:
        assert not point.converged
        assert point.message.startswith("not converged: not converged after 11 iterations (")
        found = still_words(point.message.removeprefix("not converged: "))
        assert found["state"] == "in the branch losses reached "
        assert found["tail"] == RAISE_LOSSES
    later = system_curve(pumped_wye(12), "PU", num_points=5)
    assert [point.converged for point in later.points] == [True] * 5


def test_with_no_active_control_other_stops_keep_their_words() -> None:
    """The same network at Maximum iterations 10 (ten flow changes, too few for the rule): the
    message is the inner solve's alone, as before."""
    outer = slow_pipe(10)
    assert not outer.converged
    assert outer.gga.still_converging is None
    assert outer.message == outer.gga.message
    assert outer.message.startswith("not converged after 10 iterations (")
    assert outer.message.endswith(" m)")


def test_returning_only_to_states_already_solved_keeps_its_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Where the fallbacks of a failed solve lead only to states already solved, the message
    says so, as before, even when that solve was still converging at its limit: the 0.3 m spool,
    whose active PRV's solve is (``test_a_prv_on_a_short_spool_is_reported_still_converging``),
    with ``_open_bad_valves`` finding every option tried."""
    project = prv_spool(0.3)
    built = build_network(project, fluid_properties(project.fluid))
    monkeypatch.setattr(status, "_open_bad_valves", lambda *args, **kwargs: (False, ["V"]))
    outer = status.run_outer_loop(built, tolerance=1e-9, max_iterations=100)
    assert not outer.converged
    assert outer.gga.still_converging is not None  # the rule holds ...
    assert outer.message == (  # ... and the words are as before
        f"{outer.gga.message}; opening or closing the active control valves (V) only returns to "
        "states already solved"
    )


# --------------------------------------------------- no converging words beside "no steady state"

OLD_WORDS = "; the status and branch-loss updates keep returning to this state"


def prv_spool_cut_demand(max_iterations: int = 100) -> Project:
    """The 0.3 m spool of ``prv_spool`` with an ideal tee T1 before V, on whose branch 10 m of
    pipe, an FCV FCV2 (setpoint 0.02 m³/s) set failed closed and 10 m of pipe lead to
    assigned-flow node AF1, taking 0.01 m³/s (round 2's review, B1; test inputs): AF1 reaches no
    reservoir through open elements, so no steady state carries its flow, whatever Maximum
    iterations is."""
    comps = [
        reservoir("R1", level=50.0),
        tee("T1"),
        valve("V", "prv", setpoint=SETPOINT),
        reservoir("R2", level=5.0),
        valve("FCV2", "fcv", setpoint=0.02, status="failed_closed"),
        assigned_flow("AF1", 0.01),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("T1", "run_inlet"), length=100.0, diameter=0.1),
        connection("L1b", ("T1", "run_outlet"), ("V", "inlet"), length=1.0, diameter=0.1),
        connection(
            "L2",
            ("V", "outlet"),
            ("R2", "port_1"),
            length=0.3,
            diameter=0.1,
            fittings=[{"type": "exit"}],
        ),
        connection("L3", ("T1", "branch"), ("FCV2", "inlet"), length=10.0, diameter=0.1),
        connection("L4", ("FCV2", "outlet"), ("AF1", "port_1"), length=10.0, diameter=0.1),
    ]
    return make_project(comps, conns, fluid=custom_fluid(RHO, MU), max_iterations=max_iterations)


def test_beside_no_steady_state_the_returning_words_are_as_before() -> None:
    """The rules lead back to V's active state, whose solve stopped at 100 iterations still
    converging (the rule holds), but the same message says that no steady state carries AF1's
    flow (``GgaResult.disconnected_sections``): raising Maximum iterations cannot help, so the
    words are today's, with no "still converging" and no suggestion to raise. At the schema's
    largest Maximum iterations the solve still does not converge, for the same reason."""
    project = prv_spool_cut_demand()
    built = build_network(project, fluid_properties(project.fluid))
    outer = status.run_outer_loop(built, tolerance=1e-9, max_iterations=100)
    assert not outer.converged
    failed = outer.residual_solve
    assert failed.still_converging is not None  # the rule holds ...
    assert failed.disconnected_sections  # ... beside a part with no steady state
    assert "not solved: no reservoir or reference node reaches assigned-flow node 'AF1'" in (
        failed.message
    )
    assert outer.message == f"{failed.message}{OLD_WORDS} (control valves: V)"
    message = not_converged_message(solve_project(project))
    assert message == outer.message
    assert "still converging" not in message
    assert "raising" not in message
    at_the_largest = solve_project(prv_spool_cut_demand(MAX_ITERATIONS_ALLOWED))
    assert not at_the_largest.converged
    assert "no steady state carries that flow" in at_the_largest.convergence.message


def test_beside_an_over_control_note_the_returning_words_are_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 0.3 m spool, still converging at 100 iterations, with ``_over_control_note`` made
    to return a note (as it does where an assigned-flow node is fed only through a control that
    cannot pass its flow, or controls are over-controlled): the words are today's."""
    project = prv_spool(0.3)
    built = build_network(project, fluid_properties(project.fluid))
    note = "a note that no steady state exists; "
    monkeypatch.setattr(status, "_over_control_note", lambda *args, **kwargs: (note, list(args[3])))
    outer = status.run_outer_loop(built, tolerance=1e-9, max_iterations=100)
    assert not outer.converged
    failed = outer.residual_solve
    assert failed.still_converging is not None
    assert not failed.disconnected_sections
    assert outer.message == f"{note}{failed.message}{OLD_WORDS} (control valves: V)"


def slow_pipe_cut_demand(max_iterations: int) -> status.OuterLoopResult:
    """``slow_pipe`` with a second port on R2, from which 10 m of pipe, an FCV FCV2 set failed
    closed (a fixed status: no active control) and 10 m of pipe lead to assigned-flow node AF1
    taking 0.01 m³/s (test inputs): AF1 has no steady state."""
    comps = [
        reservoir("R1", level=DELTA),
        reservoir("R2", level=0.0, ports=("port_1", "port_2")),
        valve("FCV2", "fcv", setpoint=0.02, status="failed_closed"),
        assigned_flow("AF1", 0.01),
    ]
    conns = [
        connection("P1", ("R1", "port_1"), ("R2", "port_1")),
        connection("L3", ("R2", "port_2"), ("FCV2", "inlet"), length=10.0),
        connection("L4", ("FCV2", "outlet"), ("AF1", "port_1"), length=10.0),
    ]
    project = make_project(comps, conns, fluid=custom_fluid(RHO, MU))
    built = build_network(project, fluid_properties(project.fluid))
    [link] = [k for k in built.network.links if k.connection_id == "P1"]
    link.law = SlopeScaledLaw(C, 20.0)
    link.initial_flow = 0.0
    return status.run_outer_loop(built, tolerance=1e-9, max_iterations=max_iterations)


def test_with_no_active_control_beside_no_steady_state_the_words_are_as_before() -> None:
    """No control is active and the solve stopped at 100 iterations still converging (P1's
    slope-scaled law, as in ``slow_pipe``), but its message says that no steady state carries
    AF1's flow: the message is the inner solve's alone, as before."""
    outer = slow_pipe_cut_demand(100)
    assert not outer.converged
    assert outer.gga.still_converging is not None
    assert outer.gga.disconnected_sections
    assert "no steady state carries that flow" in outer.gga.message
    assert outer.message == outer.gga.message
    assert "still converging" not in outer.message


def test_with_no_active_control_beside_an_over_control_note_the_words_are_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``slow_pipe`` at 100 iterations (still converging, no control active) with
    ``_over_control_note`` made to return a note: the message is the note and the inner
    solve's message, as before."""
    note = "a note that no steady state exists; "
    monkeypatch.setattr(status, "_over_control_note", lambda *args, **kwargs: (note, []))
    outer = slow_pipe(100)
    assert not outer.converged
    assert outer.gga.still_converging is not None
    assert not outer.gga.disconnected_sections
    assert outer.message == note + outer.gga.message


# ---------------------------------------------------------------------------- the words alone


def decline_of(limit: int, further: int | None) -> SteadyDecline:
    """A decline by 0.5 per iteration (test input), stopped at ``limit``, its estimate
    ``further`` (None: no estimate)."""
    changes = tuple(geometric(1.0e-6, 0.5))
    return SteadyDecline(limit, changes, 0.5, 1.0e-12, further)


def words_message(limit: int, words: str) -> str:
    return (
        f"not converged after {limit} iterations (largest flow change 1e-06 m³/s, continuity "
        f"residual 0 m³/s, energy residual 0 m); {words}"
    )


@pytest.mark.parametrize(
    ("limit", "further", "advice"),
    [
        (100, 900, RAISE),  # 100 + 900 is the largest value itself: a raise reaches it
        (100, 901, PAST),  # one more: past it, and still a raise
        (999, 1, RAISE),
        (999, 2, PAST),
        (100, None, RAISE),  # no estimate: a raise, and no number
        (999, None, RAISE),
        (MAX_ITERATIONS_ALLOWED, 1, AT_THE_LARGEST),
        (MAX_ITERATIONS_ALLOWED, 5000, AT_THE_LARGEST),
        (MAX_ITERATIONS_ALLOWED, None, AT_THE_LARGEST),
    ],
)
def test_the_advice_follows_the_limit_and_never_waits_on_the_estimate(
    limit: int, further: int | None, advice: str
) -> None:
    """Below the schema's largest Maximum iterations a raise is always suggested: where the
    limit plus the estimate is within that largest value, as a raise at most to it; where it
    goes past it, as a raise to it, saying that the estimate goes past it; with no estimate, as
    the first. At the largest value the words say that it is the largest already."""
    words = status._converging_words(decline_of(limit, further), BACK)
    found = still_words(words_message(limit, words))
    assert found["state"] == "of this state "
    assert found["further"] == (None if further is None else str(further))
    assert found["tail"] == f"{BACK}, and {advice}"


@pytest.mark.parametrize(
    ("limit", "statuses", "solve", "advice"),
    [
        (100, False, "the solve", RAISE),
        (1000, False, "the solve", AT_THE_LARGEST),
        (100, True, "the solve in the statuses reached", RAISE_RULED),
        (1000, True, "the solve in the statuses reached", AT_THE_LARGEST),
    ],
)
def test_with_no_estimate_the_words_state_no_number(
    limit: int, statuses: bool, solve: str, advice: str
) -> None:
    """Where the decline's rate is not steady (``SteadyDecline.further`` None), the words give
    the decline and the advice, and no estimate of further iterations. With no control active,
    where the network has elements whose statuses their rules decide (``statuses``), the words
    name the statuses reached, and the advice to raise Maximum iterations says that the status
    rules may change them once it converges (proposal solver-limits.md §3 D4b); at the largest
    Maximum iterations there is no such advice."""
    words = status._converging_words(decline_of(limit, None), "", statuses=statuses)
    assert words == (
        f"{solve} was still converging when it reached Maximum iterations ({limit}): its "
        f"largest flow change fell in each of its last {STEADY_DECLINE_ITERATIONS} iterations, "
        f"from 1e-06 m³/s to 9.77e-10 m³/s, each time to 0.5 or less of the one before; {advice}"
    )
    assert "further" not in words
    assert "about" not in words
    assert "stop tolerance" not in words


@pytest.mark.parametrize(
    ("limit", "further", "advice"),
    [
        (100, 900, RAISE_RULED),
        (100, 901, PAST_RULED),
        (100, None, RAISE_RULED),
        (MAX_ITERATIONS_ALLOWED, 1, AT_THE_LARGEST),
    ],
)
def test_with_no_active_control_and_status_rules_the_advice_names_them(
    limit: int, further: int | None, advice: str
) -> None:
    """Proposal solver-limits.md §3 D4b: with no control active and elements whose statuses
    their rules decide, each advice to raise Maximum iterations says that the status rules may
    change the statuses reached once the solve converges (where the estimate goes past the
    schema's largest value, after saying so); at the largest value the words are as without
    them. With an active control (``back``) the words are as before: ``statuses`` is not read."""
    words = status._converging_words(decline_of(limit, further), "", statuses=True)
    found = still_words(words_message(limit, words))
    assert found["state"] == "in the statuses reached "
    assert found["further"] == (None if further is None else str(further))
    assert found["tail"] == advice
    with_back = status._converging_words(decline_of(limit, further), BACK, statuses=True)
    assert with_back == status._converging_words(decline_of(limit, further), BACK)
    assert with_back.startswith("the solve of this state was still converging")


@pytest.mark.parametrize(
    ("statuses", "state", "raise_", "past"),
    [
        (False, "in the branch losses reached ", RAISE_LOSSES, PAST_LOSSES),
        (True, "in the statuses and branch losses reached ", RAISE_BOTH, PAST_BOTH),
    ],
    ids=["branch-losses", "statuses-and-branch-losses"],
)
@pytest.mark.parametrize(("limit", "further"), [(100, 900), (100, 901), (100, None), (1000, 1)])
def test_with_no_active_control_and_crane_branches_the_advice_names_their_losses(
    statuses: bool, state: str, raise_: str, past: str, limit: int, further: int | None
) -> None:
    """The review of slice D, finding D4b-branch-updates: with no control active and crane-model
    branches, whose losses the outer loop updates once a solve converges (``branch_losses``), the
    words name the branch losses reached (and the statuses, where status rules decide some), and
    each advice to raise Maximum iterations says that the branch-loss updates (the status and
    branch-loss updates) may change them once the solve converges, after saying where the
    estimate goes past the schema's largest value; at the largest value the words are as without
    them. With an active control (``back``) the words are as before: neither is read."""
    decline = decline_of(limit, further)
    words = status._converging_words(decline, "", statuses=statuses, branch_losses=True)
    found = still_words(words_message(limit, words))
    assert found["state"] == state
    assert found["further"] == (None if further is None else str(further))
    if limit == MAX_ITERATIONS_ALLOWED:
        assert found["tail"] == AT_THE_LARGEST
    else:
        assert found["tail"] == (past if further == 901 else raise_)
    with_back = status._converging_words(decline, BACK, statuses=statuses, branch_losses=True)
    assert with_back == status._converging_words(decline, BACK)
    assert with_back.startswith("the solve of this state was still converging")


FLOW_PART = (
    "the solve of this state was still converging when it reached Maximum iterations (100): its "
    f"largest flow change fell in each of its last {STEADY_DECLINE_ITERATIONS} iterations, from "
    "1e-06 m³/s to 9.77e-10 m³/s, each time to 0.5 or less of the one before"
)
ENERGY_PART = (
    ", and its largest energy residual fell in each of them too, from 0.001 m to 0.000107 m, "
    "each time to 0.801 or less of the one before"  # 0.8 as a double lies above 0.8
)


@pytest.mark.parametrize(
    ("stop", "further", "expected"),
    [
        (
            1.0e-12,
            32,
            f"{FLOW_PART}{ENERGY_PART}; at those rates its flow change would be within its stop "
            "tolerance (1e-12 m³/s) and its energy residual within its tolerance (1e-07 m) in "
            "about 32 further iterations, an estimate for those two alone (the continuity "
            "residual and the other links' energy residuals must also meet their tolerances)",
        ),
        (
            1.0e-3,
            32,
            f"{FLOW_PART}, ending within its stop tolerance (0.001 m³/s){ENERGY_PART}; at that "
            "rate its energy residual would reach its tolerance (1e-07 m) in about 32 further "
            "iterations, an estimate for the energy residual alone (the continuity residual "
            "and the other links' energy residuals must also meet their tolerances)",
        ),
        (1.0e-12, None, f"{FLOW_PART}{ENERGY_PART}"),
        (1.0e-3, None, f"{FLOW_PART}, ending within its stop tolerance (0.001 m³/s){ENERGY_PART}"),
    ],
    ids=["both", "energy-alone", "both-no-estimate", "within-no-estimate"],
)
def test_the_words_name_what_the_estimate_counts(
    stop: float, further: int | None, expected: str
) -> None:
    """With the energy residual's decline recorded (falling by 0.8 per iteration from 1e-3 m, its
    tolerance 1e-7 m; test inputs), the words give it after the flow change's; where the flow
    change is within its stop tolerance they say so; the estimate names what it counts: both
    (each outside its tolerance) or the energy residual alone (the flow change within its stop),
    the continuity residual and the other links' energy residuals left to meet their own (round
    5's review of CS-3, N4: another link's can fail its tolerance while the largest falls towards
    its own). With no estimate, no number."""
    decline = SteadyDecline(
        100,
        tuple(geometric(1.0e-6, 0.5)),
        0.5,
        stop,
        further,
        energies=tuple(falls(1.0e-3, 0.8)),
        energy_ratio=0.8,
        energy_tol=1.0e-7,
    )
    words = status._converging_words(decline, BACK)
    assert words == f"{expected}; {BACK}, and {RAISE}"
    parsed = still_words(words_message(100, words))
    assert parsed["state"] == "of this state "
    assert parsed["kind"] == (None if further is None else "both" if stop < 1e-9 else "energy")


def test_one_further_iteration_is_singular() -> None:
    """An estimate of 1 reads "about 1 further iteration" (round 2's review, N3)."""
    words = status._converging_words(decline_of(100, 1), BACK)
    assert "in about 1 further iteration, an estimate for the flow change alone" in words
    assert "iterations, an estimate" not in words
    many = status._converging_words(decline_of(100, 2), BACK)
    assert "in about 2 further iterations, an estimate for the flow change alone" in many


@pytest.mark.parametrize(
    ("ratio", "text"),
    [
        (0.95139568, "0.952"),  # the 0.3 m spool's largest ratio, which read 0.951 rounded
        (0.85109863, "0.852"),  # the 1 m spool's
        (0.951, "0.951"),  # the float lies just below 0.951 (asserted below): 0.951 bounds it
        (0.5, "0.5"),  # exact
        (0.9991, "0.9991"),  # three digits would read 1.00; the float lies just below 0.9991
        (0.9996, "0.9997"),  # three digits would read 1.00; the float lies just above 0.9996
        (0.99999, "0.999991"),  # five digits would read 1.0000; the float lies above 0.99999
        (1.0 - 2.0**-53, "0.9999999999999999"),  # the largest float below 1
    ],
)
def test_a_ratio_is_printed_as_a_bound_below_one(ratio: float, text: str) -> None:
    """The largest ratio rounded up, never down (round 2's review, N2), to three significant
    digits, or to as many more as keep it below 1, from the float's exact value: "each time to
    R or less of the one before" is then true, R ≥ ratio, and R < 1. Expected values from the
    float's exact value (``Fraction``), written out above."""
    assert status._below_one(ratio) == text
    exact, bound = Fraction(ratio), Fraction(text)
    assert exact <= bound < 1
    if text == "0.951":
        assert exact < Fraction(951, 1000)
    if text == "0.9991":
        assert exact < Fraction(9991, 10000)
    if text == "0.9997":
        assert Fraction(9996, 10000) < exact
    if text == "0.999991":
        assert Fraction(99999, 100000) < exact


def test_a_printed_ratio_bounds_the_exact_quotient_not_the_float_one() -> None:
    """Round 4's review of CS-3, W3: for a = 0.0007413670747279298 and b = 0.0005560253060459474
    (test inputs found by its random search) the float quotient b / a is 0.75, 3.7e-17 below the
    exact quotient (``Fraction``). The words bound the exact quotient of the window's values
    (``status._largest_ratio``): "each time to 0.751 or less", not 0.75, which their last ratio
    exceeds. A window halving exactly (powers of two) and then falling from a to b."""
    a, b = 0.0007413670747279298, 0.0005560253060459474
    assert b / a == 0.75
    exact = Fraction(b) / Fraction(a)
    assert Fraction(3, 4) < exact < Fraction(3, 4) + Fraction(1, 10**16)
    assert status._below_one(b / a) == "0.75"  # the float's bound, true of the float alone
    changes = (*(a * 2.0 ** (WINDOW - 2 - k) for k in range(WINDOW - 1)), b)
    assert status._largest_ratio(changes) == exact
    assert status._below_one(status._largest_ratio(changes)) == "0.751"
    words = status._converging_words(SteadyDecline(100, changes, b / a, 1.0e-12, None), "")
    assert "each time to 0.751 or less of the one before" in words


def test_a_ratio_of_zero_prints_zero() -> None:
    """Round 5's review of CS-3, N1: ``status._below_one`` of 0 returns (it looped without end).
    No window gives it: each value of a falling window is above 0."""
    assert status._below_one(0.0) == "0"
    assert status._below_one(Fraction(0)) == "0"


@pytest.mark.parametrize(
    ("value", "tolerance", "shown"),
    [
        (2.0e-7, 1.0e-7, ("2e-07", "1e-07")),  # apart at three digits
        (1.0013e-7, 1.0e-7, ("1.001e-07", "1e-07")),
        (1.00004e-7, 1.0e-7, ("1.00004e-07", "1e-07")),
        (1.0048e-7, 1.0e-7, ("1.0048e-07", "1e-07")),  # 1.005e-07 at four
        (3.31464e-11, 3.31412e-11, ("3.3146e-11", "3.3141e-11")),  # 3.315e-11 at four
        (12249.7, 12248.5, ("12249.7", "12248.5")),  # 12250 at five
        (0.3125, 0.3121, ("0.3125", "0.3121")),  # 0.3125 from four digits on
        (0.3125, math.nextafter(0.3121, 0.0), ("0.3125", "0.31209999999999993")),  # not 0.3121
        (math.nextafter(1.0e-7, 1.0), 1.0e-7, ("1.0000000000000001e-07", "1e-07")),
        (math.nextafter(1.0e-11, 1.0), 1.0e-11, ("1.0000000000000001e-11", "1e-11")),
        (
            1.015e-14,
            math.nextafter(1.015e-14, 0.0),
            ("1.01499999999999997e-14", "1.0149999999999998e-14"),
        ),
    ],
    ids=[
        "three",
        "four",
        "six",
        "past-a-five",
        "both-past-a-five",
        "past-a-five-and-a-zero",
        "repr-past-a-five",
        "repr-not-four-digits",
        "one-ulp",
        "not-sixteen",
        "repr-past-a-five-not-a-tie",
    ],
)
def test_a_value_and_its_tolerance_print_apart(
    value: float, tolerance: float, shown: tuple[str, str]
) -> None:
    """Round 5's review of CS-3, B1: a value above its tolerance and that tolerance print to three
    significant digits, or to the fewest more that tell them apart, passing over the prints of the
    value below, and one floating-point step apart, as the shortest strings that read back as
    each (``repr``). A print of the value that ends in a 5 just past its third digit takes more
    digits (round 6's review, N1), trailing zeros aside (12250; round 7's review, R1). Where no
    print of 15 digits or fewer qualifies, the tolerance prints as its ``repr``, not as its
    four-digit print (round 8's review, S3), and the value as its ``repr`` too, which ends in such
    a 5 only at an exact tie (0.3125; R2): where the value is the double nearest such a print and
    not that decimal (1.015e-14, whose ``repr`` is '1.015e-14' and whose exact value is
    1.01499999999999996…e-14), it takes the fewest more figures of its exact value that show its
    side of the tie, 18 here, read back as the same double (proposal solver-limits.md §3 D6b).
    16 digits are not tried: 1e-11 and the double above it print apart at 16 and read back alike
    (round 6's review, N2). Expected strings from Python's own formatting of the test inputs
    (the last, of their exact decimal values, ``Decimal``), written out above."""
    assert status._apart(value, tolerance) == shown


def four_ending_in_five(text: str) -> bool:
    """Whether a print's figures, trailing zeros aside, are four ending in a 5."""
    figures = Decimal(text).normalize().as_tuple().digits
    return len(figures) == 4 and figures[3] == 5


def test_the_fallback_print_never_ends_in_a_five_past_its_third_digit() -> None:
    """Proposal solver-limits.md §3 D6b: the double nearest 1.015e-14 against the double below it
    prints apart at no 15 digits or fewer (each print of it is 1.015e-14), and its ``repr`` is
    '1.015e-14', which rounds half up to 1.02e-14, while its value, 1.01499999999999996…e-14 in
    exact decimal, is 1.01e-14 at three digits, as the message's first part prints it. Its print
    takes the fewest more figures of its exact value that show that side: one fewer still reads
    as that tie, and the print reads back as the same double. An exact tie (0.3125, the double
    of that decimal itself) keeps its ``repr``."""
    value = 1.015e-14
    below = math.nextafter(value, 0.0)
    shown, tolerance = status._apart(value, below)
    assert shown != "1.015e-14"
    assert not four_ending_in_five(shown)
    assert float(shown) == value
    assert tolerance == repr(below)
    assert float(tolerance) == below
    figures = len(Decimal(shown).normalize().as_tuple().digits)
    exact = Decimal(value)
    assert four_ending_in_five(f"{exact:.{figures - 2}e}")  # one fewer: still the tie
    assert Decimal(shown) == round(exact, figures - 1 - exact.adjusted())
    assert three_digits(shown, ROUND_HALF_UP) == f"{value:.3g}" == "1.01e-14"
    assert three_digits(shown, ROUND_HALF_EVEN) == f"{value:.3g}"
    tie = status._apart(0.3125, math.nextafter(0.3125, 0.0))
    assert tie == ("0.3125", repr(math.nextafter(0.3125, 0.0)))
    assert Decimal(float("0.3125")) == Decimal("0.3125")  # the double is that decimal exactly


def falling_window(first: float, last: float) -> tuple[float, ...]:
    """WINDOW values falling from ``first`` to ``last`` (test inputs), evenly spaced, each at
    least one floating-point step below the one before (``first`` at least WINDOW − 1 steps
    above ``last``)."""
    values = [first]
    for k in range(1, WINDOW - 1):
        even = first + (last - first) * k / (WINDOW - 1)
        values.append(min(even, math.nextafter(values[-1], 0.0)))
    assert values[-1] > last
    values.append(last)
    return tuple(values)


def window_decline(
    first: float,
    last: float,
    stop: float,
    further: int | None,
    energies: tuple[float, float, float] | None = None,
) -> SteadyDecline:
    """A decline stopped at 100 iterations whose flow window falls from ``first`` to ``last``,
    with that stop and estimate, and with ``energies`` (first, last, tolerance) an energy window
    falling from the first to the last above that tolerance (test inputs)."""
    changes = falling_window(first, last)
    ratio = max(b / a for a, b in itertools.pairwise(changes))
    if energies is None:
        return SteadyDecline(100, changes, ratio, stop, further)
    window = falling_window(energies[0], energies[1])
    return SteadyDecline(
        100,
        changes,
        ratio,
        stop,
        further,
        energies=window,
        energy_ratio=max(b / a for a, b in itertools.pairwise(window)),
        energy_tol=energies[2],
    )


@pytest.mark.parametrize(
    ("first", "last", "stop", "further", "expected"),
    [
        (1.23490e-05, 1.23478e-05, 1.23477e-05, 3, ("1.2349e-05", "1.23478e-05", "1.23477e-05")),
        (1.2252e-05, 1.2251e-05, 1.0e-06, None, ("1.2252e-05", "1.2251e-05", None)),
        (1.2252e-05, 1.2251e-05, 1.2e-05, 7, ("1.2252e-05", "1.2251e-05", "1.2e-05")),
        (1.23418e-05, 1.23416e-05, 1.2341e-05, 30, ("1.23418e-05", "1.23416e-05", "1.2341e-05")),
    ],
    ids=["the-design", "last-rounds-up-at-three", "beside-its-stop", "last-rounds-up-apart"],
)
def test_a_fall_smaller_than_a_three_digit_step_never_prints_as_a_rise(
    first: float, last: float, stop: float, further: int | None, expected: tuple[str, ...]
) -> None:
    """Proposal solver-limits.md §3 D6a: a window that falls by less than one three-digit step
    printed its first value at three digits, beside its last at three or at the digits that print
    it apart from its stop (``status._apart``): 'from 1.23e-05 m³/s to 1.23478e-05 m³/s' (the
    design's window), a rise. The review of D6 found a per-value fix wrong where the last's
    print rounds up past the first: 1.2251e-05 reads 1.23e-05 at three (no estimate, its stop
    far below, or beside a stop of 1.2e-05), and 1.23416e-05 reads 1.2342e-05 at five apart from
    its stop of 1.2341e-05. The two print at one number of significant digits, the fewest from
    three at which they differ and the last prints as ``_apart`` would have it (apart from its
    stop where the words give an estimate; not four figures ending in a 5), so rounding, monotone,
    keeps the first above the last: six, five, five and six digits here (test inputs; expected
    strings from Python's own formatting at those digits, written out above)."""
    words = status._converging_words(window_decline(first, last, stop, further), "")
    found = still_words(words_message(100, words))
    assert found["state"] is None  # "the solve": neither statuses nor branch losses named
    assert (found["first"], found["last"], found["stop"]) == expected
    assert float(str(found["first"])) > float(str(found["last"]))
    if expected[2] is not None:
        assert float(str(found["last"])) > float(str(found["stop"]))


def test_an_energy_fall_smaller_than_a_three_digit_step_never_prints_as_a_rise() -> None:
    """Proposal solver-limits.md §3 D6a, the energy window: its first and last values print at
    one number of significant digits as the flow window's do, its last apart from its tolerance
    where the words give an estimate (the review's third window, in metres; test inputs)."""
    decline = window_decline(
        1.0e-3, 1.0e-6, 1.0e-12, 30, energies=(1.23418e-05, 1.23416e-05, 1.2341e-05)
    )
    found = still_words(words_message(100, status._converging_words(decline, BACK)))
    assert found["state"] == "of this state "
    assert found["kind"] == "both"
    assert (found["efirst"], found["elast"], found["tol"]) == (
        "1.23418e-05",
        "1.23416e-05",
        "1.2341e-05",
    )
    assert (found["first"], found["last"]) == ("0.001", "1e-06")


def random_window(rng: random.Random) -> tuple[float, float]:
    """A first and a last value of a falling window, first at least WINDOW − 1 floating-point
    steps above last (seeded test inputs): a few steps apart, near a four-figure print ending in
    a 5, or any fall up to about two thirds."""
    kind = rng.random()
    if kind < 0.3:
        last = 10.0 ** rng.uniform(-14.0, 3.0)
        first = last
        for _ in range(WINDOW - 1 + rng.randint(0, 30)):
            first = math.nextafter(first, math.inf)
        return first, last
    if kind < 0.6:
        middle = (rng.randrange(100, 1000) * 10 + 5) * 10.0 ** rng.randint(-17, 0)
        last = middle * (1.0 + rng.choice((-1.0, 1.0)) * 10.0 ** rng.uniform(-16.0, -5.0))
    else:
        last = 10.0 ** rng.uniform(-14.0, 3.0)
    first = last * (1.0 + 10.0 ** rng.uniform(-14.0, -0.2))
    floor = last
    for _ in range(WINDOW - 1):
        floor = math.nextafter(floor, math.inf)
    return max(first, floor), last


def random_beside(rng: random.Random, value: float, *, above: bool) -> float:
    """A tolerance below ``value`` (or at or above it, with ``above``): a few floating-point
    steps away, a little or far (seeded test inputs)."""
    toward = math.inf if above else 0.0
    kind = rng.random()
    if kind < 0.3:
        beside = value if above and rng.random() < 0.3 else math.nextafter(value, toward)
        for _ in range(rng.randint(0, 3)):
            beside = math.nextafter(beside, toward)
        return beside
    factor = 10.0 ** rng.uniform(-15.0, -0.5) if kind < 0.8 else rng.uniform(0.5, 0.99)
    return value * (1.0 + factor) if above else value * (1.0 - factor)


def test_a_falling_window_prints_falling_on_its_side_of_its_tolerance() -> None:
    """Proposal solver-limits.md §3 D6a: for windows falling from a first to a last value (seeded
    test inputs: a few floating-point steps apart, beside four-figure prints ending in a 5, or
    any fall), with stop tolerances below the last change (the words estimating where the change
    would reach it, or giving no estimate) or at or above it (within its stop), and energy
    windows above their tolerances, the words print each first value strictly above its last as
    read back; a last value the words say would reach its tolerance strictly above that tolerance,
    a flow change within its stop at or below it; and each last value so that its print rounds,
    half up and half even alike, to its three-digit print in the message's first part, unless the
    print is that value exactly, four figures ending in a 5 (``status._apart``)."""
    rng = random.Random(20261215)
    for _ in range(3000):
        first, last = random_window(rng)
        within = rng.random() < 0.3
        stop = random_beside(rng, last, above=within)
        further = None if rng.random() < 0.3 else rng.randint(1, 900)
        energies = None
        if within or rng.random() < 0.5:  # within its stop the energy residual counts
            efirst, elast = random_window(rng)
            energies = (efirst, elast, random_beside(rng, elast, above=False))
        decline = window_decline(first, last, stop, further, energies)
        words = status._converging_words(decline, BACK)
        found = still_words(words_message(100, words))
        case = (first, last, stop, further, energies, words)
        assert found["state"] == "of this state ", case
        pairs = [(found["first"], found["last"], last)]
        if energies is not None:
            pairs.append((found["efirst"], found["elast"], energies[1]))
        for shown_first, shown_last, value in pairs:
            assert shown_first is not None, case
            assert shown_last is not None, case
            assert float(shown_first) > float(shown_last), case
            if four_ending_in_five(shown_last):
                assert Decimal(shown_last) == Decimal(value), case  # an exact tie
            else:
                three = f"{value:.3g}"
                assert three_digits(shown_last, ROUND_HALF_UP) == three, case
                assert three_digits(shown_last, ROUND_HALF_EVEN) == three, case
        if within:
            assert found["within"] is not None, case
            assert float(str(found["last"])) <= float(found["within"]), case
        elif further is not None:
            assert found["stop"] is not None, case
            assert float(str(found["last"])) > float(found["stop"]), case
        if energies is not None and further is not None:
            assert found["tol"] is not None, case
            assert float(str(found["elast"])) > float(found["tol"]), case


def test_a_value_prints_above_its_tolerance_at_the_fewest_digits() -> None:
    """For values above their tolerances across 30 decades, and both on one side of a four-figure
    print ending in a 5 (seeded test inputs, down to a few floating-point steps apart), the two
    print apart, the value above its tolerance as read back, each to the fewest digits from three
    that tell them apart with the value's print rounding to its three-digit print, half up and
    half even alike (in exact decimal). Where no print of 15 digits or fewer does (round 7's
    review of CS-3, R1: values of 1e4 or more beside such a print), the tolerance prints as its
    ``repr``, and the value as a string that reads back as it: its ``repr``, unless that is four
    figures ending in a 5 and the value is not that decimal exactly, where it takes more figures
    of its exact value (1.425e-14 among these inputs; proposal solver-limits.md §3 D6b), so that
    it never ends in such a 5 but at an exact tie and rounds to its three-digit print as above
    (before, ``repr`` throughout, which can so end: '1.425e-14' rounds half up to 1.43e-14 beside
    the first part's 1.42e-14)."""
    rng = random.Random(20261129)
    pairs = []
    for _ in range(4000):
        tolerance = 10.0 ** rng.uniform(-15.0, 15.0)
        pairs.append((tolerance * (1.0 + 10.0 ** rng.uniform(-16.0, 0.0)), tolerance))
        steps = rng.randint(1, 4)
        value = tolerance
        for _ in range(steps):
            value = math.nextafter(value, math.inf)
        pairs.append((value, tolerance))
    for _ in range(2000):
        middle = (rng.randrange(100, 1000) * 10 + 5) * 10.0 ** rng.randint(-18, 12)
        near, far = sorted(10.0 ** rng.uniform(-16.0, -5.0) for _ in range(2))
        if rng.random() < 0.5:  # below the print, the tolerance further below
            pairs.append((middle * (1.0 - near), middle * (1.0 - far)))
        else:  # above it, the tolerance nearer
            pairs.append((middle * (1.0 + far), middle * (1.0 + near)))
    for value, tolerance in pairs:
        if not value > tolerance:
            continue
        shown = status._apart(value, tolerance)
        assert shown[0] != shown[1], (value, tolerance)
        assert float(shown[0]) > float(shown[1]), (value, tolerance)
        three = f"{value:.3g}"
        digits = next(
            (
                d
                for d in range(3, 16)
                if f"{value:.{d}g}" != f"{tolerance:.{d}g}"
                and three_digits(f"{value:.{d}g}", ROUND_HALF_UP) == three
                and three_digits(f"{value:.{d}g}", ROUND_HALF_EVEN) == three
            ),
            None,
        )
        if digits is None:
            assert shown[1] == repr(tolerance), (value, tolerance)
            assert float(shown[0]) == value, (value, tolerance)
            if four_ending_in_five(repr(value)) and Decimal(repr(value)) != Decimal(value):
                assert not four_ending_in_five(shown[0]), (value, tolerance)
                exact = Decimal(value)
                figures = len(Decimal(shown[0]).normalize().as_tuple().digits)
                assert four_ending_in_five(f"{exact:.{figures - 2}e}"), (value, tolerance)
                assert Decimal(shown[0]) == round(exact, figures - 1 - exact.adjusted())
            else:
                assert shown[0] == repr(value), (value, tolerance)
            if not four_ending_in_five(shown[0]):
                assert three_digits(shown[0], ROUND_HALF_UP) == three, (value, tolerance)
                assert three_digits(shown[0], ROUND_HALF_EVEN) == three, (value, tolerance)
        else:
            assert shown == (f"{value:.{digits}g}", f"{tolerance:.{digits}g}")


def ceiling_below_one(x: Fraction) -> Fraction:
    """For 0 < x < 1: x rounded up to three significant digits, or to the fewest more whose
    rounding up stays below 1 (the contract of ``status._below_one``), in exact arithmetic."""
    e = -1
    while x < Fraction(10) ** e:
        e -= 1  # 10^e ≤ x < 10^(e+1)
    digits = 3
    while True:
        unit = Fraction(10) ** (e - digits + 1)
        bound = math.ceil(x / unit) * unit
        if bound < 1:
            return bound
        digits += 1


def test_a_printed_ratio_is_the_ceiling_below_one() -> None:
    """For ratios across (0, 1) (seeded test inputs, and the floats at and next to three-digit
    decimals), the printed R is the float's exact value rounded up to three significant digits,
    or to the fewest more that stay below 1 (``ceiling_below_one``), written in plain decimals
    with no trailing zero: R ≥ ratio, R < 1, and no looser."""
    rng = random.Random(20261129)
    ratios = [rng.random() for _ in range(2000)]
    ratios += [rng.uniform(0.99, 1.0) for _ in range(500)]
    for k in range(1, 1000):
        ratios += [math.nextafter(k / 1000, 0.0), k / 1000, math.nextafter(k / 1000, 1.0)]
    for ratio in ratios:
        if not 0.0 < ratio < 1.0:
            continue
        text = status._below_one(ratio)
        assert text.startswith("0."), (ratio, text)
        assert not text.endswith("0"), (ratio, text)
        assert Fraction(text) == ceiling_below_one(Fraction(ratio)), (ratio, text)
        assert Fraction(ratio) <= Fraction(text) < 1
