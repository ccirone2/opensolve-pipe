"""The reading at a reported zero flow (proposals/solver-limits.md §5 OP-1/OP-2; CLAUDE.md D20).

A plate whose discharge coefficient is tiny (an entered C near rule (d)'s edge, or one used as a
blind) takes the whole head across it at a round-off flow, which the results report as exactly 0
(|Q| ≤ 1e-12 max|Q| + 1e-14 m³/s). Through 1.6.6 the reading was computed from that reported
flow, ISO 5167-2 eq. (1) solved for Δp, (1 − β⁴)/(C_M² β⁴) · ρ v|v|/2: inf · 0, so null, where
the factor overflows (OP-1), and 0 Pa beside the whole head otherwise (OP-2).

The reading now comes from the solved head loss h where the reported flow is 0 and h lies
beyond the energy stop test's tolerance of the law's head loss there (0): with the law h = K
v|v|/(2g) at the same flow, v|v| = 2 g h/K, so

    Δp = (1 − β⁴)/(C_M² β⁴) · ρ (2 g h/K)/2 = ρ g h (1 − β⁴)/((C_M β²)((C_M β²) K)),

K at C_L (the law's), both coefficients at a flow of 0 (held at Re_lo where eq. (4) is used),
and the vena contracta drop the same way with C_L. A plate on a dead-end link reads exactly 0
(it carries no flow by continuity), and a negative h is a reverse head, flagged as reverse flow
is. Where h lies within the stop test's tolerance (ENERGY_TOL + 4ε × the largest of the two
EGLs and h, CLAUDE.md D7), the reading is the one at the reported flow, 0: the formula would
only reproduce the heads' round-off there.

Expected values are derived here: C from fluids' C_Reader_Harris_Gallagher at the mass flow
whose Re_D is Re_lo (decision 7: Re_lo = max(5000, 16000 β²) at D and D/2 tappings), K from
fluids' discharge_coefficient_to_K, and the closed form above; never from the orifice code.
Edge plates are found by bisection over the doubles of the entered C on rule (d) (decision 17),
which defines the edge, on a grid written out here.
"""

import math
import struct
from fractions import Fraction
from typing import Any

import pytest
from fluids.constants import g
from fluids.flow_meter import C_Reader_Harris_Gallagher, discharge_coefficient_to_K

from opensolve_pipe.models.components import OrificeTaps
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.solver import solve_project
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.npsh import atmospheric_pressure
from opensolve_pipe.services.solver.orifice import OrificeLaw, fluid_refusal, refusal
from opensolve_pipe.services.solver.results import build_solved_state
from opensolve_pipe.services.solver.status import run_outer_loop

from .helpers import connection, custom_fluid, custom_pipe, plug, project_dict, reservoir
from .test_orifice import line as orifice_line
from .test_orifice import plate as orifice_plate

D, BORE = 0.2, 0.1
"""m: the documented plate's pipe and bore (D20), β = 0.5."""
DOCUMENTED_C = 2.0773717524832402e-153
"""The documented plate's entered C at flange taps (D20 'Limits': accepted, one double above
the edge), which converges at a reported flow of 0 in 1000 kg/m³ at 10 Pa·s."""
VISCOUS = (1000.0, 10.0)
WATER = (998.0, 1.0e-3)
ENERGY_TOL = 1.0e-7
"""m: the solver's energy stop test (CLAUDE.md D7, gga.ENERGY_TOL), restated."""
EPS = 2.0**-52
"""The machine epsilon of a double (IEEE 754 binary64)."""
FLUIDS_TAPS = {"corner": "corner", "flange": "flange", "d_and_d_2": "D and D/2"}
"""fluids' names of the tap sets (``fluids.flow_meter.ORIFICE_*_TAPS``)."""


def stop_tolerance(h1: float, h2: float) -> float:
    """The energy stop test's tolerance on a link between EGLs h1 and h2 with loss h1 − h2:
    ENERGY_TOL + 4ε × the largest of |h1|, |h2| and |h1 − h2| (CLAUDE.md D7)."""
    return ENERGY_TOL + 4.0 * EPS * max(abs(h1), abs(h2), abs(h1 - h2))


def iso_c(d: float, bore: float, rho: float, mu: float, re: float, taps: str) -> float:
    """ISO 5167-2's C (eq. (4), fluids) at the mass flow whose Re_D is ``re``."""
    m = math.pi * d * mu * re / 4.0
    return float(C_Reader_Harris_Gallagher(d, bore, rho, mu, m, FLUIDS_TAPS[taps]))


def coefficients(
    entered: float, taps: str, rho: float, mu: float, d: float = D, bore: float = BORE
) -> tuple[float, float, float]:
    """(C_M, C_L, K) of a C entered at corner or flange taps, at a flow of 0: C_M the entered C
    as entered (decision 14), C_L = C_e · r with r = C(D and D/2)/C(taps) held at Re_lo
    (decisions 7, 13), K = fluids' discharge_coefficient_to_K at C_L (decision 5)."""
    beta = bore / d
    re_lo = max(5000.0, 16000.0 * beta * beta)  # D and D/2 tappings (decision 7)
    ratio = iso_c(d, bore, rho, mu, re_lo, "d_and_d_2") / iso_c(d, bore, rho, mu, re_lo, taps)
    c_l = entered * ratio
    return entered, c_l, float(discharge_coefficient_to_K(d, bore, c_l))


def from_head(rho: float, h: float, beta: float, c: float, k: float) -> float:
    """ρ g h (1 − β⁴)/((C β²)((C β²) K)): eq. (1) with v|v| = 2 g h/K (module docstring)."""
    cb2 = c * beta * beta
    return rho * g * h * (1.0 - beta**4) / (cb2 * (cb2 * k))


def plate(c: float, taps: str | None = "flange", bore: float = BORE) -> dict[str, Any]:
    data: dict[str, Any] = {
        "type": "orifice",
        "id": "O1",
        "name": "O1",
        "elevation": 0.0,
        "ports": [{"id": "inlet", "nominalSize": 0.2}, {"id": "outlet", "nominalSize": 0.2}],
        "boreDiameter": bore,
        "dischargeCoefficient": c,
    }
    if taps is not None:
        data["taps"] = taps
    return data


def pipe() -> list[dict[str, Any]]:
    return [custom_pipe(10.0, D, 4.5e-5)]


def plate_line(
    c: float,
    fluid: tuple[float, float],
    up: float = 10.0,
    down: float = 0.0,
    taps: str | None = "flange",
) -> Project:
    """R1 (level ``up``) → 10 m → O1 → 10 m → R2 (level ``down``), 0.2 m pipes."""
    comps = [reservoir("R1", level=up), plate(c, taps), reservoir("R2", level=down)]
    conns = [
        connection("L1", ("R1", "port_1"), ("O1", "inlet"), pipes=pipe()),
        connection("L2", ("O1", "outlet"), ("R2", "port_1"), pipes=pipe()),
    ]
    data = project_dict(comps, conns, fluid=custom_fluid(*fluid), max_iterations=1000)
    return Project.model_validate(data)


def plate_spur(c: float, fluid: tuple[float, float], taps: str = "flange") -> Project:
    """R1 (level 10 m) → 10 m → O1 → 10 m → a plug: the plate on a dead-end link."""
    comps = [reservoir("R1", level=10.0), plate(c, taps), plug("PL")]
    conns = [
        connection("L1", ("R1", "port_1"), ("O1", "inlet"), pipes=pipe()),
        connection("L2", ("O1", "outlet"), ("PL", "port_1"), pipes=pipe()),
    ]
    data = project_dict(comps, conns, fluid=custom_fluid(*fluid), max_iterations=1000)
    return Project.model_validate(data)


def with_outlet_head(project: Project, outlet: float) -> SolvedState:
    """The project solved, then mapped to results with the plate's outlet EGL set to
    ``outlet``: a converged solve that ends with that head across the plate (the mapping's
    rules under test do not depend on how the solve got there)."""
    built = build_network(project, fluid_properties(project.fluid))
    options = project.settings.solver_options
    outer = run_outer_loop(
        built, tolerance=options.tolerance, max_iterations=options.max_iterations
    )
    assert outer.converged, outer.message
    outer.gga.heads[built.network.node_index["O1:outlet"]] = outlet
    p_atm, source = atmospheric_pressure(project)
    return build_solved_state(built, outer, p_atm, source)


def reverse_flags(state: SolvedState) -> list[Any]:
    return [
        f
        for f in state.flags
        if f.code == "CORRELATION_OUT_OF_RANGE" and f.details.get("limit") == "reverseFlow"
    ]


def trace_value(state: SolvedState, name: str) -> float:
    [value] = [v.value for v in state.trace.elements["O1"].intermediates if v.name == name]
    return value


READING = "Differential pressure Δp at the taps (the reading)"
VENA = "Vena contracta drop (1 − β⁴)/(C_L² β⁴) ρ v²/2"


# --------------------------------------------------------------------------- the reading from h


@pytest.mark.parametrize(
    ("entered", "fluid", "about"),
    [(DOCUMENTED_C, VISCOUS, 97952.9), (1.0e-14, WATER, 97757.04)],
    ids=["documented_plate", "water_c_1e-14"],
)
def test_the_reading_at_a_reported_zero_flow_comes_from_the_head_loss(
    entered: float, fluid: tuple[float, float], about: float
) -> None:
    """The documented plate in 1000 kg/m³ at 10 Pa·s (1.6.6: null, OP-1) and a C of 1e-14 in
    water (1.6.6: 0 Pa, OP-2), each between reservoirs 10 m apart: converged at a reported flow
    of 0 with the whole 10 m across the plate (the pipes lose nothing at a round-off flow: below
    1e-12 m of head at it). The reading is ρ g h (1 − β⁴)/((C_M β²)((C_M β²) K)), about
    97,952.9 Pa and 97,757.04 Pa: ρ g h r², since K ≈ (1 − β⁴)/(C_L² β⁴) for so small a C
    and C_L = C_M r, with r² about 0.99884. The vena contracta drop is the same with C_L, and
    the trace gives both with the note that the flow is a round-off flow reported as 0."""
    rho, mu = fluid
    state = solve_project(plate_line(entered, fluid))
    assert state.converged, state.convergence.message
    o = state.orifice_results["O1"]
    assert o.flow == 0.0
    assert o.head_loss == pytest.approx(10.0, abs=ENERGY_TOL)
    beta = BORE / D
    c_m, c_l, k = coefficients(entered, "flange", rho, mu)
    assert o.meter_discharge_coefficient == c_m
    assert o.discharge_coefficient == c_l
    assert o.loss_coefficient == pytest.approx(k, rel=1e-13)
    derived = from_head(rho, 10.0, beta, c_m, k)
    assert abs(derived - about) < 0.05
    assert o.differential_pressure is not None
    # The closed form at the solved h, and at the whole 10 m within the stop test's tolerance.
    assert o.differential_pressure == pytest.approx(
        from_head(rho, o.head_loss, beta, c_m, k), rel=1e-12
    )
    assert o.differential_pressure == pytest.approx(derived, rel=2.0 * ENERGY_TOL / 10.0)
    assert o.differential_pressure < o.pressure_loss  # r² < 1: C_L below C_M
    assert o.vena_contracta_pressure is None
    assert trace_value(state, READING) == o.differential_pressure
    assert trace_value(state, VENA) == pytest.approx(
        from_head(rho, o.head_loss, beta, c_l, k), rel=1e-12
    )
    trace = state.trace.elements["O1"]
    assert any(
        "At a reported flow of 0 with a head loss beyond the energy stop test's tolerance: "
        "Δp = ρ g h (1 − β⁴)/((C_M β²)((C_M β²) K)) and Δp_vc = ρ g |h| (1 − β⁴)/((C_L β²)"
        "((C_L β²) K))" in e
        for e in trace.equations
    )
    [note] = [n for n in trace.notes if n.startswith("Reported flow 0 with a head loss")]
    assert "round-off flow, reported as 0" in note
    assert "only reproduce their round-off" in note
    assert not any(n.startswith("No flow:") for n in trace.notes)
    assert reverse_flags(state) == []


@pytest.mark.parametrize(
    ("entered", "fluid"),
    [(DOCUMENTED_C, VISCOUS), (1.0e-14, WATER)],
    ids=["documented_plate", "water_c_1e-14"],
)
def test_a_reverse_head_at_a_reported_zero_flow_is_flagged_as_reverse_flow(
    entered: float, fluid: tuple[float, float]
) -> None:
    """The reservoirs swapped (0 m → 10 m): h = −10 m at a reported flow of 0, so a round-off
    flow runs from outlet to inlet. The reading is the closed form at that h (negative, signed
    as the head loss), and the plate carries the reverse-flow CORRELATION_OUT_OF_RANGE, as a
    negative flow does, with the head loss in place of the flow (which is reported as 0), and
    the trace's reverse note. 1.6.6: a reading of null or 0 Pa, and no flag."""
    rho, mu = fluid
    state = solve_project(plate_line(entered, fluid, up=0.0, down=10.0))
    assert state.converged, state.convergence.message
    o = state.orifice_results["O1"]
    assert o.flow == 0.0
    assert o.head_loss == pytest.approx(-10.0, abs=ENERGY_TOL)
    c_m, _, k = coefficients(entered, "flange", rho, mu)
    assert o.differential_pressure == pytest.approx(
        from_head(rho, o.head_loss, BORE / D, c_m, k), rel=1e-12
    )
    assert o.differential_pressure is not None
    assert o.differential_pressure < 0.0
    [flag] = reverse_flags(state)
    assert flag.component_id == "O1"
    assert flag.details == {"limit": "reverseFlow", "headLoss": o.head_loss}
    assert flag.message == (
        f"orifice 'O1': its head loss is negative ({o.head_loss:.6g} m) at a reported flow of 0, "
        "so a round-off flow runs from outlet to inlet; ISO 5167-2's coefficient is for flow "
        "onto the plate's upstream face, and the loss is taken as for forward flow at the same "
        "flow rate"
    )
    notes = state.trace.elements["O1"].notes
    assert any(n.startswith("Reverse head at a reported flow of 0: h = -10 m < 0") for n in notes)


def test_a_plate_without_taps_has_no_reading_and_its_vena_drop_from_the_head_loss() -> None:
    """A C of 1e-14 entered without taps (used as entered at every flow, decision 13) in water
    between reservoirs 10 m apart: no reading (no taps), and the trace's vena contracta drop
    is ρ g |h| (1 − β⁴)/((C_L β²)((C_L β²) K)) with C_L the entered C (1.6.6: 0 Pa there, from
    the reported flow), with the note's words for a plate without taps."""
    rho, _ = WATER
    state = solve_project(plate_line(1.0e-14, WATER, taps=None))
    assert state.converged, state.convergence.message
    o = state.orifice_results["O1"]
    assert (o.flow, o.differential_pressure) == (0.0, None)
    k = float(discharge_coefficient_to_K(D, BORE, 1.0e-14))
    assert trace_value(state, VENA) == pytest.approx(
        from_head(rho, o.head_loss, BORE / D, 1.0e-14, k), rel=1e-12
    )
    [note] = [
        n
        for n in state.trace.elements["O1"].notes
        if n.startswith("Reported flow 0 with a head loss")
    ]
    assert "C_L and K are their values at a flow of 0, and the vena contracta drop comes" in note
    assert not any(
        e.startswith("At a reported flow of 0") and "C_M" in e
        for e in state.trace.elements["O1"].equations
    )


# --------------------------------------------------------------------------- the guards


def test_a_head_at_the_heads_round_off_reads_zero_and_is_not_flagged() -> None:
    """Between reservoirs both at level 0 m the plate of ``plate_line`` (C 0.6, flange taps)
    converges at flow 0 with a head loss of about −7e-24 m, the round-off of the heads: the
    formula would read a negative pressure there and flag reverse flow (the review's point 3).
    Within the energy stop test's tolerance the reading is the one at the reported flow,
    exactly 0, with no flag. A guard: 1.6.6 read 0 from the flow."""
    state = solve_project(plate_line(0.6, WATER, up=0.0, down=0.0))
    assert state.converged, state.convergence.message
    o = state.orifice_results["O1"]
    assert o.flow == 0.0
    assert 0.0 < abs(o.head_loss) <= stop_tolerance(0.0, 0.0)
    assert o.differential_pressure == 0.0
    assert reverse_flags(state) == []
    assert trace_value(state, READING) == 0.0
    assert trace_value(state, VENA) == 0.0


def test_the_reading_comes_from_h_only_beyond_the_stop_tolerance() -> None:
    """Between equal heads (``test_orifice``'s C1 line, both surfaces at 5 m, C 0.6 entered at
    flange taps) the plate converges at a reported flow of exactly 0 with no head across it.
    With the head across it set within the energy stop test's tolerance (one unit in the last
    place of 5 m, and half the tolerance, either way) the reading stays exactly 0, with no
    reverse flag; beyond it (twice the tolerance, either way) it is the closed form at that h,
    and the negative one is flagged. 1.6.6 read 0 at every h."""
    project = orifice_line(orifice_plate(taps="flange", c=0.6), z1=0.0, level1=5.0, level2=5.0)
    rho, mu = WATER
    d, bore = 0.1023, 0.05115  # test_orifice's pipes and plate
    c_m, _, k = coefficients(0.6, "flange", rho, mu, d=d, bore=bore)
    tol = stop_tolerance(5.0, 5.0)
    for h in (math.ulp(5.0), -math.ulp(5.0), 0.5 * tol, -0.5 * tol):
        state = with_outlet_head(project, 5.0 - h)
        o = state.orifice_results["O1"]
        assert (o.flow, o.differential_pressure) == (0.0, 0.0), h
        assert reverse_flags(state) == [], h
    for h in (2.0 * tol, -2.0 * tol):
        state = with_outlet_head(project, 5.0 - h)
        o = state.orifice_results["O1"]
        assert o.flow == 0.0
        assert o.head_loss == pytest.approx(h, rel=1e-6)
        assert o.differential_pressure == pytest.approx(
            from_head(rho, o.head_loss, bore / d, c_m, k), rel=1e-12
        )
        assert len(reverse_flags(state)) == (1 if h < 0.0 else 0)


def test_a_plate_on_a_dead_end_link_reads_exactly_zero() -> None:
    """A plate before a plug carries no flow by continuity (``results.dead_end_links``): its
    reading is exactly 0 and it is not flagged, whatever head its solve leaves across it. Here
    the outlet's EGL is set 1 m above the inlet's, far beyond the stop test's tolerance: the
    formula would read about −9.8 kPa with a reverse flag (the review's −4.3e-7 Pa, op_dead.py,
    is the same rule at a round-off head). A guard: 1.6.6 read 0 there, from the flow."""
    state = with_outlet_head(plate_spur(0.61, WATER, "corner"), 11.0)
    o = state.orifice_results["O1"]
    assert o.head_loss == pytest.approx(-1.0, abs=ENERGY_TOL)
    assert (o.flow, o.differential_pressure) == (0.0, 0.0)
    assert reverse_flags(state) == []
    assert trace_value(state, READING) == 0.0
    assert not any(
        n.startswith("Reported flow 0 with a head loss") for n in state.trace.elements["O1"].notes
    )


def test_the_reviewers_dead_end_plate_converges_and_reads_zero() -> None:
    """The review's spur (op_dead.py): R1 (10 m) → O1 (D 0.2 m, bore 0.1 m, flange taps, C 1e-14,
    water) → a plug. 1.6.6 stops on a singular step (the plate's weight is lost); with the
    re-run of SB-1 (proposals/solver-limits.md §5) it converges at flow 0 with a head loss of
    about −4.4e-11 m, which the prototype read as −4.3e-7 Pa. The reading is exactly 0."""
    state = solve_project(plate_spur(1.0e-14, WATER))
    assert state.converged, state.convergence.message
    o = state.orifice_results["O1"]
    assert (o.flow, o.differential_pressure) == (0.0, 0.0)
    assert reverse_flags(state) == []


# --------------------------------------------------------------------------- the edge plates


def _bits(x: float) -> int:
    return int(struct.unpack("<q", struct.pack("<d", x))[0])


def _double(bits: int) -> float:
    return float(struct.unpack("<d", struct.pack("<q", bits))[0])


EDGE_PIPES: tuple[float, ...] = (
    *(1.0e-60, 1.0e-30, 1.0e-10, 1.0e-6, 1.0e-3, 0.005461, 0.0217),
    *(0.05, 0.1, 0.2, 0.45, 1.0, 3.0, 10.0),
)
"""m: pipes from 1e-60 m to 10 m, as the 449-plate bisection of 1.6.2 (D20 'Limits',
open-defects-2.md §9 item 1), whose grid is not in the repository; this one is written out."""
EDGE_BETAS: tuple[float, ...] = (
    *(0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.56, 0.6),
    *(0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.97),
)
"""β from 0.05 to 0.97, below rule (b)'s limit (about 0.9706, orifice.least_coefficient)."""


def _edge_c(d: float, bore: float, taps: OrificeTaps) -> float | None:
    """The least double C_e that rule (d) accepts (decision 17: ``refusal`` returns None), by
    bisection over the bit patterns of positive doubles (which order as the doubles do), the
    refusal monotone in C_e (D20); None where no C_e in [1e-300, 1e-6] is refused and another
    accepted (another rule refuses the plate at every C_e)."""
    low, high = _bits(1.0e-300), _bits(1.0e-6)
    if refusal(d, bore, _double(low), taps, g) is None:
        return None
    if refusal(d, bore, _double(high), taps, g) is not None:
        return None
    while high - low > 1:
        mid = (low + high) // 2
        if refusal(d, bore, _double(mid), taps, g) is None:
            high = mid
        else:
            low = mid
    return _double(high)


def test_the_formula_is_finite_on_every_edge_plate() -> None:
    """On the 370 grid plates with an edge (corner and flange taps, ``EDGE_PIPES`` ×
    ``EDGE_BETAS``, 448 plates; rule (b) refuses the other 78 at every C: flange taps on pipes
    up to 1 mm, and at high β on 5.461 mm and 21.7 mm), each at its edge C_e (the least rule
    (d) accepts, so C_M β² is as small, and K as large, as any accepted plate's), the reading
    and the vena contracta drop from a head loss are finite, of h's sign, and equal to
    ρ g h (1 − β⁴)/(C² β⁴ K) evaluated exactly (rationals) from the same doubles to within 8
    units in the last place: no partial product overflows or loses its digits (K ≤ the largest
    double × min(1, 2 g A²) at the least C and K ≈ (1 − β⁴)/(C_L² β⁴), so C β² and C β² K stay
    normal doubles, their product of the order of 1). Heads from 1e-6 m to 1e5 m, in water and
    in 1000 kg/m³ at 10 Pa·s. 1.6.6 had no such reading."""
    plates = 0
    edge_taps: tuple[OrificeTaps, ...] = ("corner", "flange")
    for taps in edge_taps:
        for d in EDGE_PIPES:
            for beta in EDGE_BETAS:
                bore = beta * d
                edge = _edge_c(d, bore, taps)
                if edge is None:
                    continue
                plates += 1
                for rho, mu in (WATER, VISCOUS):
                    if fluid_refusal(d, bore, rho, mu, edge, taps) is not None:
                        continue
                    law = OrificeLaw(d, bore, rho, mu, edge, taps, g)
                    st = law.state(0.0)
                    assert st.meter_c is not None
                    assert math.isfinite(st.k)
                    for h in (1.0e-6, 10.0, -10.0, 1.0e5):
                        for c in (st.meter_c, st.loss_c):
                            got = law.pressure_from_head(h, c, st.k)
                            exact = (
                                Fraction(rho)
                                * Fraction(g)
                                * Fraction(h)
                                * Fraction(law.one_minus_beta4)
                                / (Fraction(c) ** 2 * Fraction(law.beta) ** 4 * Fraction(st.k))
                            )
                            assert math.isfinite(got), (taps, d, beta, h)
                            assert (got > 0.0) == (h > 0.0), (taps, d, beta, h)
                            assert abs(Fraction(got) - exact) <= 8 * EPS * abs(exact), (
                                taps,
                                d,
                                beta,
                                h,
                            )
    assert plates == 370
