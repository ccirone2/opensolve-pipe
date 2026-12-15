"""The plain 'singular matrix' message gains the facts that are true without a threshold
(proposal solver-limits.md §5 SB-2; method 1.6.7).

Where the Newton step's matrix is singular and no weight lost in rounding is found that leaves a
part of the network with no fixed or held head (``gga.lost_weights`` finds none), 1.6.6 said only
"the linear system could not be solved (singular matrix)". The message now names the link whose
weight 1/(dh/dQ) is the smallest share of a sum in the matrix, in units in the last place of the
sum of the other weights at its end, with its slope and flow, and the iterate's largest flow and
where it is; the NOT_CONVERGED flag gives them as singularStepWeakestAt,
singularStepWeakestShare, singularStepLargestFlow and singularStepLargestFlowAt (finite values
only). Shares are computed here independently, with ``math.fsum`` and ``math.ulp``.
"""

import dataclasses
import math
import re
from typing import Any

import numpy as np

from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import Flag, SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.gga import solve_gga
from opensolve_pipe.services.solver.network import NORMAL
from opensolve_pipe.services.solver.results import build_solved_state
from opensolve_pipe.services.solver.status import OuterLoopResult

from .test_bridge_steps import parallel_pair
from .test_singular_step import NUM, SINGULAR, cv_of

C_PAIR = 5.623413251903491e18
"""s²/m⁵: VA's coefficient in the design's parallel pair before a plug (VB's 1.37 times it): VB's
weight 0.248 units in the last place of the others' at the tee, lost, but VA's kept, so no one
link cuts the tee off and nothing is named (design-sl/C sb2_weak.py)."""
NONE_FOUND = (
    "no weight 1/(dh/dQ) lost in rounding was found to leave a part of the network with no "
    "fixed or held head"
)


def pair() -> Project:
    return parallel_pair(cv_of(C_PAIR), cv_of(1.37 * C_PAIR), "plug")


def not_converged(state: SolvedState) -> Flag:
    assert not state.converged
    [flag] = [f for f in state.flags if f.code == "NOT_CONVERGED"]
    return flag


def plain_inner_solve() -> tuple[Any, Any]:
    """The pair's first inner solve, every link in its normal state: it stops on the plain
    singular step."""
    project = pair()
    built = build_network(project, fluid_properties(project.fluid))
    states = [NORMAL] * len(built.network.links)
    result = solve_gga(built.network, states, tolerance=1.0e-9, max_iterations=100)
    return built, result


def test_the_plain_message_names_the_smallest_share_and_the_largest_flow() -> None:
    """The parallel pair before a plug (HEAD: the plain message, nothing after it): VB is the
    smallest share, with its slope and flow, and the largest flow is quoted with its link; the
    flag carries the same facts as values."""
    state = solve_project(pair())
    flag = not_converged(state)
    message = state.convergence.message
    assert message.startswith(f"{SINGULAR}: in Newton iteration "), message
    assert NONE_FOUND in message
    found = re.search(
        rf"the smallest share of a sum is the weight of '([\w-]+)', {NUM} units in the last "
        rf"place of the sum of the other weights at its end \(a slope of {NUM} s/m² at a flow "
        rf"of {NUM} m³/s\)",
        message,
    )
    assert found is not None, message
    assert found[1] == "VB"
    largest = re.search(rf"the largest flow of that iterate is {NUM} m³/s, in '([\w-]+)'", message)
    assert largest is not None, message
    assert flag.details["singularStepWeakestAt"] == "VB"
    share = flag.details["singularStepWeakestShare"]
    assert isinstance(share, float)
    assert math.isfinite(share)
    assert f"{share:.3g}" == found[2]
    assert flag.details["singularStepLargestFlowAt"] == largest[2]
    flow = flag.details["singularStepLargestFlow"]
    assert isinstance(flow, float)
    assert math.isfinite(flow)
    assert flow > 0.0
    assert f"{flow:.3g}" == largest[1]
    assert "singularStepAt" not in flag.details
    assert "lost alone" not in message
    assert not re.search(r"\b(inf|nan)\b", message, re.IGNORECASE)


def test_the_share_is_the_weight_over_a_unit_in_the_last_place_of_the_others_sum() -> None:
    """Guard of new code (``gga.smallest_share``) on hand-built columns: at each column with two
    or more weights, each weight w over ulp(S), S the others' sum rounded once (``math.fsum``);
    the smallest over every column and link is the one named, and a column with one weight (the
    whole entry) gives none."""
    from opensolve_pipe.services.solver.gga import smallest_share

    # ground -0- c0 -1- c1 -2- c2, and c0 -3- c1: weights 1, 2⁻⁶⁰, 0.75, 2⁻⁵⁸.
    sc = np.array([-1, 0, 1, 0], dtype=np.int64)
    ec = np.array([0, 1, 2, 1], dtype=np.int64)
    d_inv = np.array([1.0, 2.0**-60, 0.75, 2.0**-58])
    shares: dict[tuple[int, int], float] = {}
    for column in range(3):
        at = [p for p in range(4) if column in (int(sc[p]), int(ec[p]))]
        if len(at) < 2:
            continue
        for p in at:
            others = math.fsum(float(d_inv[r]) for r in at if r != p)
            shares[(p, column)] = float(d_inv[p]) / math.ulp(others)
    (best_pos, _), best = min(shares.items(), key=lambda item: item[1])
    assert best_pos == 1
    assert smallest_share(d_inv, sc, ec, 3) == (1, best)
    # One weight per column: no share.
    assert smallest_share(np.array([1.0]), np.array([-1]), np.array([0]), 1) is None


def test_the_words_say_which_iterate_and_leave_out_what_is_missing() -> None:
    """Guard of the words (``gga.singular_message``): the iterate as for named weights; without a
    share (no column with two weights) or a largest flow, that clause is left out; with neither
    fact and nothing named, SINGULAR alone, as before."""
    from opensolve_pipe.services.solver.gga import LargestFlow, SmallestShare, singular_message

    share = SmallestShare(link=3, element_id="VB", share=0.248, slope=9.08e15, flow=-5.89e-4)
    largest = LargestFlow(link=1, element_id="L2", flow=1.04e-3)
    message = singular_message([], 3, smallest=share, largest=largest)
    assert message == (
        f"{SINGULAR}: in Newton iteration 4, at the flows after iteration 3, {NONE_FOUND}; the "
        "smallest share of a sum is the weight of 'VB', 0.248 units in the last place of the sum "
        "of the other weights at its end (a slope of 9.08e+15 s/m² at a flow of -0.000589 m³/s); "
        "the largest flow of that iterate is 0.00104 m³/s, in 'L2'"
    )
    resumed = singular_message([], 0, resumed=True, largest=largest)
    assert resumed == (
        f"{SINGULAR}: in Newton iteration 1, at the previous solve's flows, {NONE_FOUND}; the "
        "largest flow of that iterate is 0.00104 m³/s, in 'L2'"
    )
    assert singular_message([], 0) == SINGULAR


def test_the_flag_gives_finite_values_only() -> None:
    """JSON has no inf: a share or a largest flow that is not finite is left out of the details,
    the ids kept."""
    built, result = plain_inner_solve()
    assert result.message.startswith(SINGULAR)
    assert result.smallest_share is not None
    assert result.largest_flow is not None
    broken = dataclasses.replace(
        result,
        smallest_share=dataclasses.replace(result.smallest_share, share=math.inf),
        largest_flow=dataclasses.replace(result.largest_flow, flow=math.nan),
    )
    states = [NORMAL] * len(built.network.links)
    outer = OuterLoopResult(broken, states, 1, broken.iterations, False, [], broken.message)
    details = not_converged(build_solved_state(built, outer, 101325.0, "test")).details
    assert details["singularStepWeakestAt"] == result.smallest_share.element_id
    assert details["singularStepLargestFlowAt"] == result.largest_flow.element_id
    assert "singularStepWeakestShare" not in details
    assert "singularStepLargestFlow" not in details
    outer = OuterLoopResult(result, states, 1, result.iterations, False, [], result.message)
    details = not_converged(build_solved_state(built, outer, 101325.0, "test")).details
    assert details["singularStepWeakestShare"] == result.smallest_share.share
    assert details["singularStepLargestFlow"] == abs(result.largest_flow.flow)


def test_a_named_lost_weight_keeps_its_own_words() -> None:
    """Where a lost weight is named, the message is 1.6.2's, with no share or largest flow (the
    facts are for the plain message only), and the flag has none of the new details."""
    from .test_bridge_steps import first_run
    from .test_singular_step import bridge

    outcome = first_run(bridge(1.0e-6))
    state = build_solved_state(
        build_network(bridge(1.0e-6), fluid_properties(bridge(1.0e-6).fluid)),
        outcome,
        101325.0,
        "test",
    )
    details = not_converged(state).details
    assert details["singularStepAt"] == "V1"
    assert not any(key.startswith("singularStepWeakest") for key in details)
    assert "singularStepLargestFlow" not in details
    assert "smallest share" not in state.convergence.message
