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

from .helpers import (
    assigned_flow,
    connection,
    custom_fluid,
    make_project,
    reservoir,
    tee,
    two_reservoirs,
)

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
    r"(?P<state>of this state )?was still converging when it reached Maximum iterations "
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
    assert found["state"] is not None  # "the solve of this state"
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
    assert found["ratio"] == "0.952"
    assert Fraction(decline.ratio) <= Fraction(found["ratio"]) < 1


def test_the_short_spool_converges_with_more_iterations() -> None:
    """The ground truth of the words above: with Maximum iterations at its largest, the 0.3 m
    spool converges with the PRV active (loose-ends.md §3 CS-3 measured 340 iterations)."""
    result = solve_project(prv_spool(0.3, max_iterations=MAX_ITERATIONS_ALLOWED))
    assert result.converged
    assert result.valve_results["V"].state == "active"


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
    assert found["limit"] == "100"
    assert found["further"] is not None
    assert 100 + int(found["further"]) > MAX_ITERATIONS_ALLOWED
    assert found["tail"] == f"{BACK}, and {PAST}"
    assert "already the largest" not in message


def test_where_the_rule_does_not_hold_the_words_are_as_before() -> None:
    """A 0.03 m spool with V at 49,000 Pa(g) (test inputs) at the default 100 iterations falls
    in every iteration too, by about 0.991, but too slowly for the rule: its remaining change,
    estimated from its decline, is about 0.42 of its flow, more than STEADY_DECLINE_REMAINING.
    The message is today's, word for word."""
    message = not_converged_message(solve_project(prv_spool(0.03, setpoint=49_000.0)))
    assert message.startswith("not converged after 100 iterations (largest flow change ")
    assert message.endswith(OLD_TAIL)
    assert "still converging" not in message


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
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, list[tuple[SteadyDecline, gga.GgaResult]]]:
    """The message of ``project``, and each of its inner solves that stopped at its limit still
    converging, with the same inner solve from the same start at the schema's largest Maximum
    iterations (the ground truth of its estimate)."""
    found: list[tuple[SteadyDecline, gga.GgaResult]] = []
    real = status.solve_gga

    def spy(network: Any, states: Any, **kwargs: Any) -> gga.GgaResult:
        def run(limit: int) -> gga.GgaResult:
            start = kwargs["initial_flows"]
            again = {**kwargs, "max_iterations": limit}
            again["initial_flows"] = None if start is None else start.copy()
            return real(network, states, **again)

        result = run(kwargs["max_iterations"])
        if result.still_converging is not None:
            found.append((result.still_converging, run(MAX_ITERATIONS_ALLOWED)))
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


def slow_pipe(max_iterations: int) -> status.OuterLoopResult:
    """R1 (10 m) -> P1 -> R2 (0 m), no control and no branch, with P1's law replaced by the
    slope-scaled h = c·Q (α = 20, from Q₀ = 0): the outer loop's one inner solve contracts by
    ρ = 0.95 per iteration (``SlopeScaledLaw``)."""
    comps, conns = two_reservoirs(h1=DELTA, h2=0.0)
    project = make_project(comps, conns, fluid=custom_fluid(RHO, MU))
    built = build_network(project, fluid_properties(project.fluid))
    [link] = [k for k in built.network.links if k.connection_id == "P1"]
    link.law = SlopeScaledLaw(C, 20.0)
    link.initial_flow = 0.0
    return status.run_outer_loop(built, tolerance=1e-9, max_iterations=max_iterations)


def test_with_no_active_control_a_solve_still_converging_says_so() -> None:
    """The outer loop ends on a failed inner solve with no control to take out of its active
    state: before, its message was the inner solve's alone. Stopped at Maximum iterations 100
    while still converging, it now says so, with the decline, the estimate of further
    iterations and a suggestion to raise Maximum iterations, without words on status updates
    (there are none). With 1,000 iterations the same network converges."""
    outer = slow_pipe(100)
    assert not outer.converged
    decline = outer.gga.still_converging
    assert decline is not None
    message = outer.message
    assert message.startswith(outer.gga.message + "; the solve was still converging")
    found = still_words(message)
    assert found["state"] is None  # "the solve", not "the solve of this state"
    assert found["limit"] == "100"
    assert int(found["further"]) == decline.further
    assert 0 < decline.further <= MAX_ITERATIONS_ALLOWED - 100
    assert found["kind"] == "both"  # its energy residual, Δ·ρ¹⁰⁰, is above its tolerance too
    assert found["tail"] == RAISE
    assert "keep returning" not in message
    assert "lead back" not in message
    done = slow_pipe(MAX_ITERATIONS_ALLOWED)
    assert done.converged
    assert done.inner_iterations >= 100 + decline.further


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
    assert found["further"] == (None if further is None else str(further))
    assert found["tail"] == f"{BACK}, and {advice}"


@pytest.mark.parametrize(("limit", "advice"), [(100, RAISE), (1000, AT_THE_LARGEST)])
def test_with_no_estimate_the_words_state_no_number(limit: int, advice: str) -> None:
    """Where the decline's rate is not steady (``SteadyDecline.further`` None), the words give
    the decline and the advice, and no estimate of further iterations."""
    words = status._converging_words(decline_of(limit, None), "")
    assert words == (
        f"the solve was still converging when it reached Maximum iterations ({limit}): its "
        f"largest flow change fell in each of its last {STEADY_DECLINE_ITERATIONS} iterations, "
        f"from 1e-06 m³/s to 9.77e-10 m³/s, each time to 0.5 or less of the one before; {advice}"
    )
    assert "further" not in words
    assert "about" not in words
    assert "stop tolerance" not in words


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
    ],
)
def test_a_value_and_its_tolerance_print_apart(
    value: float, tolerance: float, shown: tuple[str, str]
) -> None:
    """Round 5's review of CS-3, B1: a value above its tolerance and that tolerance print to three
    significant digits, or to the fewest more that tell them apart, passing over the prints of the
    value below, and one floating-point step apart, as the shortest strings that read back as
    each (``repr``). A print of the value that ends in a 5 just past its third digit takes more
    digits (round 6's review, N1), trailing zeros aside (12250; round 7's review, R1), and where
    no print of 15 digits or fewer qualifies the ``repr`` can itself so end (0.3125; R2), the
    tolerance printed as its ``repr`` too, not as its four-digit print (round 8's review, S3).
    16 digits are not tried: 1e-11 and the double above it print apart at 16 and read back alike
    (round 6's review, N2). Expected strings from Python's own formatting of the test inputs,
    written out above."""
    assert status._apart(value, tolerance) == shown


def test_a_value_prints_above_its_tolerance_at_the_fewest_digits() -> None:
    """For values above their tolerances across 30 decades, and both on one side of a four-figure
    print ending in a 5 (seeded test inputs, down to a few floating-point steps apart), the two
    print apart, the value above its tolerance as read back, each to the fewest digits from three
    that tell them apart with the value's print rounding to its three-digit print, half up and
    half even alike (in exact decimal), or as ``repr`` where no print of 15 digits or fewer does
    (round 7's review of CS-3, R1: values of 1e4 or more beside such a print)."""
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
            assert shown == (repr(value), repr(tolerance))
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
