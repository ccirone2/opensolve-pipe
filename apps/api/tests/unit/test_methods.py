"""Methods-and-assumptions summary of a solve (design §13): the sections, assumptions and
software versions a deliverable needs."""

import re

import CoolProp
import fluids
import numpy as np
import scipy

from opensolve_pipe import __version__
from opensolve_pipe.models.piping import ENTRANCE_TYPES, EXIT_TYPES
from opensolve_pipe.models.results import MethodsSummary
from opensolve_pipe.services.solver import METHOD_CHANGELOG, METHOD_VERSION, solve_project
from opensolve_pipe.services.solver.gga import CONTINUITY_RTOL, ENERGY_TOL
from opensolve_pipe.services.solver.status import HTOL, MAX_OUTER_ITERATIONS, QTOL
from opensolve_pipe.services.solver.system_curve import MOVE_CHECKS

from .helpers import make_project, two_reservoirs

REQUIRED_SECTIONS = [
    "Network solution",
    "Pipe friction",
    "Minor losses",
    "Branches",
    "Pumps",
    "Valves",
    "Fluid properties",
    "Atmosphere and NPSH",
    "Conventions",
]


def _methods(method: str = "colebrook", **kwargs: object) -> MethodsSummary:
    comps, conns = two_reservoirs()
    return solve_project(make_project(comps, conns, method=method, **kwargs)).trace.methods


def _text(section_title: str, method: str = "colebrook") -> str:
    methods = _methods(method)
    section = next(s for s in methods.sections if s.title == section_title)
    return " ".join(section.items)


def test_sections_versions_and_method_version() -> None:
    methods = _methods()
    assert [s.title for s in methods.sections] == REQUIRED_SECTIONS
    assert methods.method_version == METHOD_VERSION
    assert methods.libraries == {
        "opensolve-pipe": __version__,
        "fluids": fluids.__version__,
        "CoolProp": CoolProp.__version__,
        "numpy": np.__version__,
        "scipy": scipy.__version__,
    }
    for section in methods.sections:
        assert section.items, section.title
    cited = {s.title for s in methods.sections if s.references}
    assert {"Network solution", "Pipe friction", "Minor losses", "Pumps", "Valves"} <= cited


def test_assumptions_cover_the_global_model() -> None:
    text = " ".join(_methods().assumptions).lower()
    for word in (
        "steady",
        "incompressible",
        "isothermal",
        "single-phase",
        "quiescent",
        "check valves",
        "control valves without an entered resistance are ideal",
    ):
        assert word in text, word


def test_assumptions_disclose_entrance_and_exit_losses_at_boundaries() -> None:
    """GOALS §4.2: no loss is added where a pipe meets a reservoir or reference node unless the
    piping has an entrance or exit fitting, and the web app's default fittings are stated."""
    [item] = [a for a in _methods().assumptions if "entrance or exit loss" in a]
    assert item.startswith(
        "No entrance or exit loss is applied where a pipe meets a reservoir or reference node "
        "unless the connection's piping has an entrance fitting ("
    )
    for kind in (*ENTRANCE_TYPES, *EXIT_TYPES):
        assert kind in item
    assert (
        "The web app adds a sharp-edged entrance where new piping leaves a reservoir and an "
        "exit where it enters one (removable), and none at a reference node"
    ) in item


def test_network_section_states_the_tolerances_and_iterations() -> None:
    text = _text("Network solution")
    assert "Todini & Pilati" in text
    assert f"{CONTINUITY_RTOL:g}" in text
    assert f"{ENERGY_TOL:g}" in text
    assert f"at most {MAX_OUTER_ITERATIONS}" in text
    assert "flow tolerance 1e-09" in text
    assert "at most 100 Newton iterations per network solve" in text
    assert "This solve:" in text
    assert "converged." in text


STOP_TEST_ITEM_1_1_0 = (
    "Converged when the largest flow change is at most the project tolerance times the largest "
    "flow (plus 1e-14 m³/s), continuity closes at every node and over every component to 1e-09 "
    "x the largest flow + 1e-14 m³/s, and the energy equation holds on every link to 1e-07 m."
)
"""The Network-solution item that states the stop test, as method 1.1.0 printed it."""
ENERGY_ROUNDOFF_SENTENCE = (
    "On each link, 8.88178e-16 x the largest magnitude among the energy grade lines at its two "
    "ends and its head loss is added to that tolerance (4 x 2.22045e-16, the machine epsilon of "
    "double precision): an allowance for the round-off of the heads that the energy residual "
    "subtracts, larger than 1e-07 m only where that magnitude exceeds 1e-07 m divided by that "
    "factor, about 1.1259e+08 m."
)
"""Method 1.2.0's sentence on the energy stop test (proposal vfd-slice2-discharge-pressure.md
§2.11.10, criterion B5): 4ε with ε = 2⁻⁵², and 1e-7 m / 4ε ≈ 1.1259e8 m."""


def test_the_stop_test_item_states_the_energy_round_off_allowance() -> None:
    """Criterion B5: the stop-test item is 1.1.0's item, one space and the sentence, byte for
    byte, in every solve (the test applies to every link of every network)."""
    items = _methods().sections[0].items
    assert items[1] == STOP_TEST_ITEM_1_1_0 + " " + ENERGY_ROUNDOFF_SENTENCE
    assert sum(ENERGY_ROUNDOFF_SENTENCE in item for item in items) == 1
    # The sentence's numbers, from the definition: 4ε, ε and 1e-7 m / 4ε.
    eps = 2.0**-52
    assert (f"{4 * eps:g}", f"{eps:g}", f"{1.0e-7 / (4 * eps):g}") == (
        "8.88178e-16",
        "2.22045e-16",
        "1.1259e+08",
    )
    # 4ε·x > 1e-7 m exactly where x > 1e-7 m / 4ε = 112,589,990.68 m, which lies below its
    # printed 1.1259e8 m: at 112,589,995 m the allowance already exceeds 1e-7 m, so the sentence
    # states the quotient and gives the printed number as "about", not as the bound.
    assert 1.0e-7 / (4 * eps) < 112_589_995.0 < 1.1259e8
    assert 4 * eps * 112_589_995.0 > 1.0e-7


def test_method_1_2_0_describes_both_fixes() -> None:
    """GOALS §4.3: C0b is method 1.2.0 (the owner's answer Q9 (a) of 2026-10-24), after 1.1.0,
    with one changelog line per fix, each stating what changes and how it was measured."""
    assert [e["version"] for e in METHOD_CHANGELOG][:3] == ["1.0.0", "1.1.0", "1.2.0"]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.2.0"]
    assert entry["date"] == "2026-10-24"
    flag, energy = entry["changes"]
    assert flag.startswith("The NOT_CONVERGED flag names where a continuity or energy residual")
    assert "only where that residual exceeds its stop tolerance" in flag
    assert "keep returning to a state whose solve failed" in flag
    assert "Only results that did not converge change" in flag
    assert energy.startswith("The energy stop test allows for the round-off of the heads")
    assert "≤ 1e-7 m + 4ε × the largest of |H_start|, |H_end| and |h(Q)|" in energy
    assert "The methods summary states the test." in energy
    for line in (flag, energy):
        assert line.endswith("(corpus comparison).")


def test_method_1_3_0_adds_the_equipment_element() -> None:
    """GOALS §4.3, proposal equipment-pressure-drop.md decision 17 and §3.5: the equipment
    element is method 1.3.0, after 1.2.0 (deployed), with one changelog line that says projects
    without equipment are unchanged."""
    assert [e["version"] for e in METHOD_CHANGELOG][:4] == ["1.0.0", "1.1.0", "1.2.0", "1.3.0"]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.3.0"]
    assert entry["date"] == "2026-10-26"
    assert entry["changes"] == [
        "Adds the equipment element: a loss between two ports from a datasheet pressure drop at a "
        "rated flow and the density of the fluid it is rated for, or from a Cv or Kv (a rated "
        "point on water, converted as for valves), at constant K (scaled with the square of the "
        "flow and with density). Flows, heads, pressures, statuses, traces, messages and system "
        "curves of projects without equipment are unchanged (corpus comparison)."
    ]


def test_method_1_4_0_adds_the_orifice_plate() -> None:
    """GOALS §4.3, proposal orifice-plate.md decision 22 and §3.9: the orifice plate is method
    1.4.0, after 1.3.0 (deployed), with one changelog line that says projects without orifices
    are unchanged."""
    assert [e["version"] for e in METHOD_CHANGELOG][:5] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
    ]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.4.0"]
    assert entry["date"] == "2026-10-28"
    assert entry["changes"] == [
        "Adds the orifice plate: ISO 5167-2's permanent pressure loss from the bore and the "
        "Reader-Harris/Gallagher discharge coefficient at D and D/2 tappings for every plate "
        "(held below ISO's lowest Reynolds number, flagged), or an entered coefficient at the "
        "plate's taps moved to D and D/2 tappings by ISO's ratio of the two tap sets' "
        "coefficients, with the differential pressure at a meter's taps and a flashing check at "
        "the vena contracta; a plate whose coefficient at D and D/2 tappings could exceed 1 is "
        "refused. Flows, heads, pressures, statuses, traces, messages and system curves of "
        "projects without orifices are unchanged (corpus comparison)."
    ]


def test_method_1_5_0_adds_the_project_library() -> None:
    """GOALS §4.3, proposal project-library.md §2.4 and the owner's answer Q5: the project library
    (with its K-at-a-stated-bore conversion) is method 1.5.0, after 1.4.0, with one changelog
    line that says projects without a project library are unchanged."""
    assert [e["version"] for e in METHOD_CHANGELOG][:6] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
        "1.5.0",
    ]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.5.0"]
    assert entry["date"] == "2026-10-28"
    [line] = entry["changes"]
    assert line.startswith("Adds the project library: ")
    assert "K = K₀ (D/d₀)⁴" in line
    assert "A fitting on a Cv or Kv entry in laminar flow is flagged" in line
    assert line.endswith(
        "Flows, heads, pressures, statuses, traces, messages and system curves of projects "
        "without a project library are unchanged (corpus comparison)."
    )


def test_method_1_6_0_adds_the_pressure_relief_valve() -> None:
    """GOALS §4.3, proposal pressure-relief-valve.md decision 23 and §3.9: the liquid pressure
    relief valve is method 1.6.0, after 1.5.0 (the project library, CLAUDE.md D22), with one
    changelog line that says projects without relief valves are unchanged."""
    assert [e["version"] for e in METHOD_CHANGELOG][:7] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
        "1.5.0",
        "1.6.0",
    ]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.0"]
    assert entry["date"] == "2026-10-29"
    assert entry["changes"] == [
        "Adds the liquid pressure relief valve: a conventional spring-loaded valve closed below "
        "its set pressure difference, its lift rising linearly with the overpressure (a "
        "convention, flagged; not the typical characteristic's surge and blowdown) to full lift "
        "at set plus overpressure (ASME's 10 % or 3 psi by default, for sets of at least 15 "
        "psi), with API 520's liquid equation Q = Kd·A·√(2Δp/ρ) at its lift on the "
        "total-pressure difference between its ports; API 526 letters and effective areas at "
        "API 520's preliminary coefficient 0.65, or a certified area and rated coefficient. "
        "Flows, heads, pressures, statuses, traces, messages and system curves of projects "
        "without relief valves are unchanged (corpus comparison)."
    ]


def test_method_1_6_1_refuses_coefficients_past_the_slope_bound() -> None:
    """GOALS §4.3 and CLAUDE.md D9, D20 (TSD §12 item 19): refusing a loss coefficient past half
    the largest double wherever the element is turns a project that solved on 1.6.0 (the element
    never evaluated, isolated) into a 422, as does D20's rule (e) for a plate whose Reynolds
    number per unit flow is not finite, so it is method 1.6.1, after 1.6.0, with a changelog
    entry that says so, that a plate's bound is on K at its discharge coefficient's upper bound,
    that a trace value whose square overflows is left out, and that every other value is
    unchanged."""
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.1"]
    assert entry["date"] == "2026-11-03"
    refusal, naming = entry["changes"]
    assert "8.988465674311579·10³⁰⁷" in refusal
    assert "which solved before, is now refused." in refusal
    assert "for a plate, its K at the upper bound of its discharge coefficient over every flow" in (
        refusal
    )
    assert naming.startswith("A solve that stops on a value that is not a finite number names")
    assert "in a converged solve, left out of the trace (a velocity whose square overflows)" in (
        naming
    )
    assert "which solved before where the solve never evaluated the plate, is now refused." in (
        naming
    )
    # Review of 1.6.1 (ST-API-01, ST-API-02, 2026-11-17): the meter's C at its own taps' Re_lo,
    # refused wherever the plate is, and a relief valve's trace slope that no longer divides by 0.
    assert "whose meter coefficient fluids cannot evaluate at those taps' own lowest Reynolds" in (
        naming
    )
    assert "and solved before where they did not (a plate closed off), as a system curve" in (
        naming
    )
    assert (
        "A relief valve whose trace's slope at zero flow divided by a product that underflows"
        in naming
    )
    assert naming.endswith(
        "Apart from these, flows, heads, pressures, statuses, traces, messages and system curves "
        "are unchanged (corpus comparison)."
    )


def test_friction_section_follows_the_method() -> None:
    assert "Clamond" in _text("Pipe friction", "colebrook")
    assert "Swamee & Jain" in _text("Pipe friction", "swamee_jain")


def test_pump_valve_and_convention_sections() -> None:
    pumps = _text("Pumps")
    assert "PchipInterpolator" in pumps
    assert "No viscosity correction" in pumps
    assert "affinity laws" in pumps
    assert "System curve" in pumps
    valves = _text("Valves")
    assert f"{HTOL:g} m in head, {QTOL:g} m³/s" in valves
    assert "Cv_to_K" in valves
    conventions = _text("Conventions")
    assert "gauge" in conventions
    assert "datum" in conventions
    assert "HGL" in conventions
    npsh = _text("Atmosphere and NPSH")
    assert "ATMOSPHERE_1976" in npsh
    assert "NPSH" in npsh
    fluid = _text("Fluid properties")
    assert "density 998 kg/m³" in fluid


def test_method_changelog_is_one_entry_per_version_in_order() -> None:
    """GOALS §4.3: METHOD_VERSION is the changelog's last entry, versions rise strictly and dates
    never go back. Two branches that each took "the next" version and both merged would leave a
    repeated or out-of-order version here (docs/workflow.md §5, item 3)."""
    versions = [tuple(int(part) for part in e["version"].split(".")) for e in METHOD_CHANGELOG]
    assert all(len(v) == 3 for v in versions)
    assert versions == sorted(set(versions)), "versions must rise strictly"
    assert METHOD_CHANGELOG[-1]["version"] == METHOD_VERSION
    dates = [e["date"] for e in METHOD_CHANGELOG]
    assert dates == sorted(dates)
    assert all(e["changes"] for e in METHOD_CHANGELOG)


def test_method_1_6_2_says_what_round_two_of_the_open_defects_changes() -> None:
    """GOALS §4.3 (docs/proposals/open-defects-2.md §4): the system duty check's verdict on a
    vertical part (C2), the system curve's limit points (C3), an orifice plate refused on 1.6.1
    and accepted now (A1), a boundary head refused and a divergence named (A2a) and the singular
    step named (A2b) change solved values and refusals, so it is method 1.6.2, after 1.6.1, with
    one changelog entry holding an item for each, and saying what is unchanged."""
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.2"]
    assert entry["date"] == "2026-11-26"
    vertical, limits, plate, boundary, singular = entry["changes"]
    assert vertical.startswith("A pump group's system duty check agrees where the group system")
    assert "passes through the duty on its vertical part" in vertical
    # The review of 2026-11-26 (AC-1): a group system curve's point at a flow where an FCV is
    # held open above its setpoint was a false valve_at_switch on 1.6.1 and now has no head, so
    # "every point … unchanged" alone was no longer true; the exception is named.
    assert vertical.endswith(
        "Apart from a point at a flow where a flow control valve is held open above its setpoint "
        "(the next item), every flow, rise and point of every group curve and group system curve "
        "is unchanged."
    )
    assert limits.startswith("A system curve also gives its limit points")
    # The review of 2026-11-26 (AC-1): the limit is a bound no steady state carries a flow
    # beyond, not the most one carries, and a grid flow at it could change.
    assert "the most flow any steady state carries" not in limits
    assert "is no longer read as another valve's switch" in limits
    assert "Apart from that, every point at the evenly spaced flows is unchanged, bit for bit" in (
        limits
    )
    assert "ORIFICE_OUT_OF_RANGE" in plate
    assert "no plate is newly refused" in plate
    assert "BOUNDARY_HEAD_OUT_OF_RANGE" in boundary
    assert "(nonFiniteBalanceAt)" in boundary
    assert "The step is unchanged, so such a solve still does not converge." in singular
    assert singular.endswith(
        "Apart from these, flows, heads, pressures, statuses, traces, messages and system curves "
        "are unchanged (corpus comparison)."
    )


def test_method_1_6_3_says_what_the_charts_limits_change() -> None:
    """GOALS §4.3 (docs/proposals/loose-ends.md §2): a system curve's point at its flow limit
    where every element across the cut passes no flow is now a vertical (SC-3), and the group
    system curve gains its limit points (SC-4), which changes those points and nothing else, so
    it is method 1.6.3, after 1.6.2, with one changelog entry holding an item for each and one
    saying what is unchanged. The 1.6.2 entry keeps its words: this one supersedes them. The
    same entry holds loose ends A2's three items (loose-ends.md §3: CS-1, CS-2 and CS-3), which
    change words and flag details only, so they join 1.6.3 rather than taking a version."""
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.3"]
    assert entry["date"] == "2026-11-28"
    vertical, limits, unchanged, closed_off, peak, converging = entry["changes"]
    assert vertical.startswith("A system curve's point at its flow limit, where every element")
    assert "openHeadBound 'lower'" in vertical
    assert "on a pump group's system curve, whose system duty check then agrees" in vertical
    assert "the point is as before" in vertical
    assert limits.startswith("A pump group's system curve also gives its limit points")
    assert "This supersedes 1.6.2's 'the group system curve gets no limit points'." in limits
    [previous] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.2"]
    assert any("the group system curve gets no limit points" in c for c in previous["changes"])
    assert unchanged.startswith(
        "Apart from these points and the words and flag details below, every point of every "
        "system curve"
    )
    assert "every flow, head, pressure, status and flag of a solve, is unchanged" in unchanged
    assert unchanged.endswith("(corpus comparison).")
    # Loose ends A2 (loose-ends.md §3): words and flag details only, every value as before.
    assert closed_off.startswith("PUMP_FLOW_REVERSAL's details say which side of a pump")
    assert "'suction' or 'discharge'" in closed_off
    assert "'both'" in closed_off
    assert closed_off.endswith("Messages are unchanged.")
    assert peak.startswith("A pump held at no flow where the system head across it exceeds")
    assert "is no longer said to have its flow reverse" in peak
    assert "(peakHead, s² × the highest point's head, and peakFlow, s × its flow)" in peak
    assert peak.endswith("Words and details only: the status and every value are as before.")
    assert converging.startswith(
        "A solve that did not converge because an inner solve stopped at Maximum iterations"
    )
    assert "keep returning to this state" in converging  # what it said before
    assert "its largest energy residual, still above its tolerance" in converging
    assert "Words only: every iteration and value is as before" in converging
    assert converging.endswith("at Maximum iterations 25 and at Tolerance 1e-5).")


def test_method_1_6_4_says_what_reading_the_pumps_along_a_bypass_changes() -> None:
    """GOALS §4.3 (docs/proposals/loose-ends.md OW-1 and CS-5, loose ends B1): a pump group whose
    station holds a bypass keeps its inlet on the pumps' suction side, its pumps read along the
    piping that joins the two sides, and is refused where they face opposite ways along it. That
    changes the reported duty and group curves of such stations (their frame) and refuses some,
    so it is method 1.6.4, after 1.6.3, with one entry saying what changes, what is refused, the
    known limit and what is unchanged."""
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.4"]
    assert entry["date"] == "2026-11-30"
    frame, refused, limit, unchanged = entry["changes"]
    assert frame.startswith("A pump group whose station holds a bypass (a way between its inlet")
    assert "keeps its inlet on the pumps' suction side whatever the case's flow" in frame
    assert "the duty's flow is now negative and its rise positive" in frame
    assert "on 1.6.3 the inlet and outlet were swapped there" in frame  # what it did before
    assert "not the port first in the network" in frame
    assert "(MEMBERS_OPPOSED, MEMBER_REVERSED)" in refused
    assert "on 1.6.3 it was accepted as mixed" in refused
    assert "runs round a pump by more than one route" in limit
    assert "the inlet is, as before, the port the duty's flow enters" in limit
    assert "(a known limit)" in limit
    assert unchanged == (
        "/solve and every pump's /system-curve are unchanged (corpus comparison), and so is "
        "every other pump group's /pump-group-curve answer, both curves, apart from the method "
        "version (every corpus group and every pump alone, against 1.6.3)."
    )


def test_method_1_6_5_says_what_loose_ends_c_changes() -> None:
    """GOALS §4.3 (docs/roadmap.md §2, loose ends C; docs/proposals/pump-lineups.md §12.2, E1): an
    element left closed beyond a Crane tee's leg held at zero flow now opens where its rule opens
    it (item 1), a fixed-speed pump whose status rule has no state it can keep runs where 1.6.4
    ended not converged (item 2), and a pump group's curve and duty read the solve's flows as
    /solve reports them (item 3). Each changes solved values, so it is method 1.6.5, after 1.6.4,
    with one entry holding an item for each, its known limits and what it did before, and one
    saying what is unchanged. The 1.6.4 entry keeps its words."""
    assert [e["version"] for e in METHOD_CHANGELOG][:12] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
        "1.5.0",
        "1.6.0",
        "1.6.1",
        "1.6.2",
        "1.6.3",
        "1.6.4",
        "1.6.5",
    ]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.5"]
    assert entry["date"] == "2026-12-02"
    held_leg, held_pump, group_flows, unchanged = entry["changes"]
    # Item 1: the held leg's zero-flow band in the closed-off re-test, and the runaway release.
    assert held_leg.startswith(
        "A pump, pressure reducing or flow control valve, check valve or relief valve that closed "
        "beyond a Crane tee's leg held at zero flow"
    )
    assert "between its two flow patterns' zero-flow limits" in held_leg
    assert "the leg is then released by its own test" in held_leg
    assert "On 1.6.4 the leg's release test read the section's missing head as a dead end" in (
        held_leg
    )  # what it did before
    assert "reported closed off with that section (ISOLATED_SECTION) or closed" in held_leg
    assert "ran at 0.01 m³/s with the PRV closed off, and now runs at 0.0328 m³/s" in held_leg
    assert "(down with a net demand, up with a net supply)" in held_leg
    assert "saying that no steady state carries the assigned flows, where one exists" in held_leg
    # its known limits, described by what happens
    assert "one stops at the limit on outer iterations although a steady state exists" in held_leg
    assert "two flow control valves in series at equal setpoints" in held_leg
    assert "is now reported as over-controlled, its pressure undetermined, which is right" in (
        held_leg
    )
    assert held_leg.count("(a known limit)") == 2
    # Item 2: the pump held running between its shutoff head and its curve's highest point.
    assert held_pump.startswith(
        "A fixed-speed pump on a curve that rises above its shutoff head, whose status rule has "
        "no state it can keep"
    )
    assert "its head stays within its curve's highest point at its speed, s²H₀,max + Htol" in (
        held_pump
    )
    assert "its reverse-flow test is kept" in held_pump
    assert "saying that statuses oscillate between states already solved" in held_pump
    assert "now runs at 0.01388 m³/s and 30.40 m" in held_pump
    # the cycles the review of loose ends C found (I2-1 to I2-3), held too
    assert "too where the cycle passes through a Crane tee's loss updates" in held_pump
    assert "where two pumps in parallel are held at once" in held_pump
    assert "a pump held stays held where the loop goes back to an earlier state" in held_pump
    assert "is solved closed, every other element in its final status and the tees' losses" in (
        held_pump
    )
    assert "where the losses do not settle within the limit on outer iterations" in held_pump
    assert "where no status rule changes any status there, that closed state holds" in held_pump
    assert "A speed-controlled pump is never held" in held_pump
    assert "so such a solve still ends not converged (statuses oscillate)" in held_pump
    assert "is still reported at no flow, even where a running point exists" in held_pump
    assert "EGL_d − EGL_s ≤ s²H₀,max + Htol at s·Q₀,peak" in held_pump
    assert "only where a pump is held; no flag is added" in held_pump
    # which of several points: not chosen, either may be reported (I2-4)
    assert "the solve reports the one its iterations reach" in held_pump
    assert "at the lower flow on some networks and at the higher on others" in held_pump
    assert held_pump.endswith("a pump started from rest reaches the lowest (a known limit).")
    # Item 3 (G): the group curve's and the duty's flows as /solve reports them.
    assert group_flows.startswith(
        "A pump group's curve, at every point and at the duty, now reads each pump's flow and "
        "the station's flow from the solve's flows as /solve reports them"
    )
    assert "A pump that runs behind a closed valve reads 0 at every rise" in group_flows
    # at a point with no flow from the inlet, the station's links within that tolerance read 0
    assert "so a pump at its shutoff head reads 0 beside the station's 0" in group_flows
    assert "a flow circulating inside the station, through a bypass" in group_flows
    assert "on 1.6.4 they carried the solver's round-off" in group_flows  # what it did before
    assert "Every duty's flow is read from the reported flows too" in group_flows
    assert "or a pump whose flow circulates inside the station with none from its inlet" in (
        group_flows
    )
    assert "where 1.6.4 had 6" in group_flows
    assert "where it was below zero it was already the grid's first flow" in group_flows
    # the point's station flow within the continuity tolerance summed over the station's nodes
    assert "within the solver's continuity tolerance summed over the station's nodes" in (
        group_flows
    )
    # a round-off duty's group system duty check is now made at zero flow, its verdict unchanged
    assert "The duty check is then made at zero flow, in the words its point at zero flow" in (
        group_flows
    )
    assert "said that the forced flow passes nowhere or that no steady state carries it" in (
        group_flows
    )
    assert group_flows.endswith("no verdict changes (corpus comparison).")
    assert unchanged.startswith("Every other result is unchanged: where none of these applies")
    assert "trace and methods text of a solve" in unchanged
    assert unchanged.endswith("are as before (corpus comparison).")


def test_method_1_6_6_says_a_pump_at_zero_flow_on_a_rising_curve_starts_forward() -> None:
    """GOALS §4.3 (the owner's answer of 2026-12-14, after CI's runners split on a held pump): a
    retried pump on a curve that rises at zero flow that its retry leaves open at zero flow is
    solved once more from its curve's highest point's flow, so CI's line, its static head equal to
    the shutoff head, gives its running point with either math kernels; where that solve does not
    converge the loop is run again as on 1.6.5, and the splits that remain are said. That changes a
    solved value where 1.6.5 reported such a pump at zero flow, so it is method 1.6.6, after 1.6.5,
    with one entry saying what changes, what it did before and its limits, and one saying what is
    unchanged. The 1.6.5 entry keeps its words. (Since 1.6.7 the current version is a later one,
    ``test_method_1_6_7_says_what_the_solver_limits_words_change``, and 1.6.6 directly follows
    1.6.5.)"""
    assert [e["version"] for e in METHOD_CHANGELOG][:13] == [
        "1.0.0",
        "1.1.0",
        "1.2.0",
        "1.3.0",
        "1.4.0",
        "1.5.0",
        "1.6.0",
        "1.6.1",
        "1.6.2",
        "1.6.3",
        "1.6.4",
        "1.6.5",
        "1.6.6",
    ]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.6"]
    assert entry["date"] == "2026-12-14"
    start, unchanged = entry["changes"]
    assert start.startswith("A fixed-speed pump on a curve that rises at zero flow, whose status")
    assert "and which that solve left open at zero flow, is solved once more from its" in start
    assert "on 1.6.5 it was reported at zero flow" in start  # what it did before
    assert "on 1.6.5 the same project reported the pump running at 0.0 m³/s on one" in start
    assert "now runs at 0.01235 m³/s with either" in start
    assert "it is run again as on 1.6.5 and that answer stands" in start
    assert "counting the Newton iterations of both solves" in start
    assert "can reach a farther one than a solve from zero flow does (a known limit)" in start
    assert "1.6.5's answer can still differ between processors" in start
    assert unchanged.startswith("Every other result is unchanged: where no such pump is left at")
    assert "no solve that converged on 1.6.5 fails to converge" in unchanged


def test_method_1_6_7_says_what_the_solver_limits_words_change() -> None:
    """GOALS §4.3, proposal solver-limits.md §2: the solver-limits branch takes one method version,
    1.6.7, after 1.6.6, its entry amended slice by slice. Slice D changes the words of solves that
    do not converge and of PUMP_FLOW_REVERSAL for a dead-headed pump (messages are solved state),
    no value: its items open the entry (D2, D3, D4b, D6, D7), each saying what it said before.
    Slice A (§4) changes solved values: a retried, or zero-flow, fixed-speed pump on a curve that
    rises at zero flow, or one closed at the tie within round-off, starts at the first crossing of
    its own head balance at the scanned flows; its item says what it did before, its examples, the
    closed tie's band and CS-2's offset kept, the scan's limit and the fallback. Slice C (§5)
    changes solved values at the schema's bounds: a run again with bridge steps (SB-1), the facts
    of a plain singular step (SB-2), a check valve whose cracking head is not a finite number
    (SB-3), an active PRV or PSV whose held head overflows (SB-4) and a plate's reading at a
    reported flow of 0 (OP-1/OP-2); each item says what it did before, with its measured
    examples and counts, what still fails, and the deadline's price. Slice B-engine (§6.1)
    changes system-curve points: its item says what the one move test admits and refuses, what
    1.6.6 did, the component-order fix and the duty check's words at a switch it keeps. Slice
    B-bounds (§6.2) changes the curve's bounds and the points at them: its item says that the
    bounds are the least cuts, what 1.6.2 to 1.6.6 took, the floor's vertical, the new 'both', the
    conservative refusal and the duty check, and since the merge of B-bounds that the state with
    the FCVs held open is solved only where its point reads it, once. Slice B-closed (§6.3)
    changes the points at a bound whose cut the rules close from every start: its item says what
    they said before, how the side is held and what is claimed and refused, the FCV of setpoint 0
    in the move test, the words, the request's allowance and order, and the corpus's changes, and
    quotes what of the B-engine item it supersedes; since the merge of B-closed and F4-F1, that
    its held solves, taking no run again, are neither counted toward the bound on the runs again
    nor left out by it. The closing item says that nothing else
    changes, as the corpus comparison and the fuzz profiles confirmed (the branch's proofs,
    2026-12-17), but the last bits of a curve's points solved from a searched point's state
    (proof-corpus F2), and the B-engine item names 1.6.6's count of /system-curve points
    (proof-corpus F1) (its list of the items that change values
    names the two items above since B-bounds, the three since B-closed, whose premise, two
    system-curve items, changed; its time clause names their move tests, bounds and held-open
    solves since the merge of B-bounds, the system-curve items' since B-closed). Since the fix of
    the branch's cross-slice and records reviews (2026-12-17): slice A's item says how a pump
    group's system curve's searches are bounded (CR-1), slice C's and B-engine's counts name the
    kernels and the build they were measured on (R-8, R-7), and the closing item names the
    plates' reverse-flow flag (R-13). The 1.6.6 entry keeps its words."""
    assert [e["version"] for e in METHOD_CHANGELOG][12:14] == ["1.6.6", "1.6.7"]
    [entry] = [e for e in METHOD_CHANGELOG if e["version"] == "1.6.7"]
    assert entry["date"] == "2026-12-15"
    (
        slow,
        farthest,
        statuses,
        prints,
        dead_head,
        first_crossing,
        bridges,
        plain_singular,
        cracking,
        held,
        reading,
        verticals,
        bounds,
        closed,
        unchanged,
    ) = entry["changes"]
    # D2: a slow, steady decline far from the root
    assert slow.startswith("A solve that did not converge because an inner solve stopped at")
    assert "slowly and steadily but far from where it converges" in slow
    assert "at least 0.75 of the one before" in slow
    assert "at least the square of the largest" in slow
    assert "on 1.6.6 the words said that the status and branch-loss updates keep returning" in slow
    assert "can be short (up to 1.37 times, measured)" in slow
    assert "which converge in 340 iterations" in slow  # with Maximum iterations 1000
    # D3: no estimate from a link other than the one farthest outside its tolerance
    assert "farther outside its own tolerance than the largest residual" in farthest
    assert "the words give no estimate of further iterations" in farthest
    assert "(215 where 300 were needed)" in farthest
    assert "is no longer said to be still converging" in farthest  # the price
    # D4b: the statuses reached
    assert "the solve in the statuses reached was still converging" in statuses
    assert "after which the status rules may change those statuses" in statuses
    # ... on the four assigned-flow networks, as measured on 1.6.7 at every limit to 1,000
    # (finding D4b-record-20072: one of them ends at its iteration limit at 13 to 17)
    assert "the project converged at no higher limit up to 1,000" in statuses
    assert "ended at its iteration limit at 13 to 17" in statuses
    assert "at every higher limit" not in statuses.split("In a network with crane-model")[0]
    # ... and the branch losses reached (the review of slice D, finding D4b-branch-updates)
    assert "the solve in the branch losses reached was still converging" in statuses
    assert "after which the branch-loss updates may change those losses" in statuses
    assert "the solve in the statuses and branch losses reached was still converging" in statuses
    assert "after which the status and branch-loss updates may change them" in statuses
    assert "ends with an unsupported flow pattern at every higher limit" in statuses
    assert statuses.endswith("A network with neither keeps the words of 1.6.6.")
    # D6: the prints
    assert "print at one number of significant digits" in prints
    assert "where 1.6.6 printed 'from 1.23e-05 m³/s', a rise" in prints
    # D6b, scoped to where it applies (finding D6b-changelog-scope)
    assert "prints more figures of its exact value where its three-digit print is the same" in (
        prints
    )
    assert "as its window's first value's, or as the tolerance's that the words say it" in prints
    assert ": 1.01499999999999997e-14, not 1.015e-14, which rounds up to 1.02e-14" in prints
    assert prints.endswith("Elsewhere it prints at three digits, as before.")
    # D7: a dead-headed pump
    assert "so it runs dead-headed at its shutoff head (… m at speed …) and is held at no flow" in (
        dead_head
    )
    assert "no longer adding that flow would reverse and that the pump's check holds it" in (
        dead_head
    )
    assert "'both its sides are closed off, so it is held at no flow (its shutoff head: …)'" in (
        dead_head
    )
    # The reason carries no count; the count is of the messages that change (finding
    # D7-changelog-count: every PUMP_FLOW_REVERSAL with a side closed off in the 1.6.6 corpus).
    assert "both were false behind a PRV that its rule closed, where flow would go forward" in (
        dead_head
    )
    assert "with it open. Every such flag's message changes (358 flags with a side closed off" in (
        dead_head
    )
    assert "in 326 corpus projects on 1.6.6: 182 discharge, 105 suction, 71 both)" in dead_head
    assert "358 such flags" not in dead_head
    assert "The flag's code, severity and details are unchanged." in dead_head
    # Slice A: the first crossing of a retried, or zero-flow, pump's own head balance
    assert first_crossing.startswith(
        "A fixed-speed pump on a curve that rises at zero flow, whose status rule closed it on "
        "reverse flow alone in a cycle, now has its open state solved again from the first "
        "crossing of its own head balance found at the scanned flows (the curve's points and "
        "four equal parts of each rising piece)"
    )
    assert "found with solves at fixed flows as for its system curve" in first_crossing
    assert "the only pump retried in that step and none is held in it" in first_crossing
    assert "the only such pump with which the solve would end open at zero flow" in first_crossing
    # the closed tie (§4 T3): re-opened only within its band of the shutoff head, which holds
    # the inputs' round-off as well as the linear solve's, and genuine offsets below 1e-9 m (the
    # review of slice A, CORRECTNESS-1 and ADVERSARIAL-4), and its rule re-opening it within the
    # band for the rest of the solve (CORRECTNESS-1: the tie's decision sticks)
    assert (
        "and, where there is none, the only such pump with which it would end closed with the head "
        "across it within max(8 ulp of its shutoff head, 1e-9 m) of that head, where round-off, of "
        "the inputs or of the linear solve, kept it closed (a genuine offset below 1e-9 m counts "
        "too), which is re-opened, its rule then re-opening it within that band for the rest of "
        "the solve"
    ) in first_crossing
    assert "where the last bits of the linear solve kept it closed" not in first_crossing
    assert "On 1.6.6 the retry started from zero flow" in first_crossing  # what it did before
    assert "ran at 0.03168 m³/s with the one and did not converge with the other" in first_crossing
    assert "now runs at 0.01456 m³/s with either" in first_crossing
    assert "which ran at 0.03306 m³/s, now runs at 0.01589 m³/s, its first stable root" in (
        first_crossing
    )
    # ... at the static head the solver computes, not the 19.2 m typed (the review of slice A,
    # TRACEABILITY-1: typed, 1.6.6 ran it at 0.02463 m³/s with either kernels)
    assert (
        "The curve 30, 32.43, 29.99, 30.71 and 13.88 m at 0 to 0.04 m³/s at speed 0.8 on 2 m and "
        "2 m pipes at a static head equal to its shutoff head as the solver computes it, 0.8 × 0.8 "
        "× 30 m = 19.200000000000003 m (R2 at 2 + 0.8 × 0.8 × 30 = 21.200000000000003 m, R1 at "
        "2 m), which ran at 0.02463 m³/s with the AVX2 kernels and stayed closed at no flow with "
        "the default ones, now runs at 0.01454 m³/s with either (entered as 21.2 m, a static head "
        "of 19.2 m as doubles, 3.6e-15 m below that shutoff head, it ran at 0.02463 m³/s with "
        "either on 1.6.6)"
    ) in first_crossing
    assert "at a static head of exactly 19.2 m" not in first_crossing
    # the closed tie of typed levels (CORRECTNESS-1, t_7_1)
    assert (
        "a line whose levels, typed 5.711 m and 25.411 m, differ by its 19.7 m shutoff head, but "
        "as doubles by 3.6e-15 m more, which stayed closed at no flow with either kernels on "
        "1.6.6, now runs at 0.00885 m³/s with either;"
    ) in first_crossing
    assert "a pump closed 1e-6 m above its shutoff head stays closed at no flow, as on 1.6.6" in (
        first_crossing
    )
    assert "inside one scanned part are not seen, and a later crossing is used (a known limit)" in (
        first_crossing
    )
    # The triggers' limits (the review of slice A, ADVERSARIAL-3 and CORRECTNESS-2).
    assert (
        "A solve that retries two or more such pumps at once, or leaves two or more open at zero "
        "flow, keeps 1.6.6's path and its dependence on the math kernels, even on independent "
        "lines (two identical two-maxima tie lines on 2 m and 2 m pipes: the statuses oscillate "
        "with the default kernels, and both pumps run at 0.0 m³/s with the AVX2 ones)."
    ) in first_crossing
    assert (
        "At an exact tie inside a larger network the kernels' last bits can still choose the "
        "answer where the open solve after a close and re-open reaches a later stable root and the "
        "pump is held there, or where the inner solve fails with the pump open at zero flow: 7 of "
        "160 tie lines beside a separate ladder of 3 Crane-tee pairs answered differently with the "
        "two kernels (44 on 1.6.6)."
    ) in first_crossing
    # A pump re-opened at the closed tie whose partner is closed off now runs (CORRECTNESS-1).
    assert (
        "In a station, a pump re-opened at the closed tie beside a pump closed off from every "
        "fixed head now runs at its crossing, where 1.6.6 held it at no flow (two of the 1.6.6 "
        "review's Crane-tee parallels, one with either kernels and one with the default ones)."
    ) in first_crossing
    assert "it is run again as on 1.6.6 and that answer stands" in first_crossing
    assert "no solve that converged on 1.6.6 fails to converge" in first_crossing
    # ... below the request's time budget only: the search and the second run take time (the
    # design review's cost finding; proposal §4, the chain)
    # ... and a solve well inside it can take several times as long (the review of slice A,
    # ADVERSARIAL-1: 1.35 s became 15.75 s, 4.55 s the budget error); the searches of one curve's
    # points stop at its allowance (ADVERSARIAL-2)
    assert (
        "fails to converge, though the search and that second run take time: a search's first "
        "solve at a fixed flow starts from the network's initial state and its others from one of "
        "its earlier solves, and a search is made at any such pump left open at zero flow, also "
        "where zero flow is the balance the pump keeps, so a solve well inside the request's time "
        "budget can take several times as long, and one near it can now run out of it;"
    ) in first_crossing
    assert "and a solve near the request's time budget can now run out of it" not in first_crossing
    assert (
        "the searches of the points of one system curve or pump group curve together run at most "
        "about as many solves at fixed flows as the curve has points, its later points being "
        "solved without a search, as on 1.6.6"
    ) in first_crossing
    # ... a pump group's system curve's as its pump's own curve's: its duty's point and first
    # start, which that curve does not solve, outside the allowance, and the rises that set its
    # default flowMax in one of their own (the cross-slice review of the solver limits, CR-1);
    # bit for bit at every flow of its grid but the duty's own, as D21 states the parity: where
    # the duty's flow is a grid flow its point is solved warm from the case's solve, within D6
    # of the pump's own or another state under D13 (the final gate of the solver limits)
    assert (
        "as on 1.6.6; a pump group's system curve's duty point and first start at its duty, "
        "which its pump's own system curve does not solve, search as a solve does, and the group "
        "curve's rises that set its default flowMax have an allowance of their own, so that the "
        "grid's allowance starts where its pump's own curve's does and a station of one pump "
        "gives its pump's system curve bit for bit at every flow of its grid but the duty's own."
    ) in first_crossing
    # Outer iterations count every run, not the solves at fixed flows (TRACEABILITY-2).
    assert (
        "Newton iteration counts include every run and every solve at a fixed flow, and outer "
        "iteration counts every run."
    ) in first_crossing
    assert "; iteration counts include every run" not in first_crossing
    # A station's other pump can start (TRACEABILITY-9); which state is A-3, the owner's.
    assert (
        "In a station of pumps in parallel the solve from the crossing can end with that pump held "
        "at no flow and another running (33 of the 1.6.6 review's parallel answers, which ended "
        "with it open at zero flow and the other closed); which state a station reports at a tie "
        "is the owner's question."
    ) in first_crossing
    # At convergence, only a pump with a head across it from the fixed heads is at a tie (the
    # review of slice A: a pump closed off was searched 39 times in the families).
    assert (
        "for the rest of the solve, each of these two counted only with both its sides reached "
        "from a reservoir or reference node through open elements (a pump closed off from them has "
        "no head across it and is at no tie). On 1.6.6 the retry started from zero flow"
    ) in first_crossing
    # CLAUDE.md D10: the iterations a search, a replaced run or 1.6.6's step spent are named.
    assert (
        "The trace and the methods summary name each search that found no crossing, with why, "
        "each run from a crossing that did not converge and was run again, and, of 1.6.6's own "
        "steps, which they did not name, each retried pump solved once more from its curve's "
        "highest point's flow and each such run that was run again as on 1.6.5, with the Newton "
        "iterations each spent."
    ) in first_crossing
    # ... and why each pump was searched (TRACEABILITY-3)
    assert (
        "Each searched pump's trace opens with why it was searched: retried alone, converged open "
        "at zero flow, or closed at the tie."
    ) in first_crossing
    assert "Speed-controlled pumps are never searched." in first_crossing
    # ... the closed tie's heads printed apart (the merge review of slices A and C, a nit)
    assert (
        "Where the head across a pump closed at the tie and its shutoff head print alike at 10 "
        "significant digits and differ, both print at the fewest more that tell them apart"
    ) in first_crossing
    # ... each in its shortest form where that is shorter (F3 of the review of the fixes)
    assert (
        "each in its shortest form that reads back as the same number where that is shorter "
        "('30.0000000001 m' beside '30 m', where both read '30 m'; '19.700000000000003 m' beside "
        "'19.7 m', not '19.699999999999999 m')"
    ) in first_crossing
    assert "first running point" not in first_crossing  # worded to the scan (§4)
    # Slice C, SB-1: a run again with bridge steps (proposal §5, with the design review's changes)
    assert bridges.startswith(
        "A nearly closed valve, or another link whose loss coefficient is very large, before a "
        "dead end or an assigned flow:"
    )
    assert "on 1.6.6 the solve ended not converged" in bridges  # what it did before
    assert "it is now run again taking bridge steps" in bridges
    assert "(a bridge, Tarjan's algorithm) is cut" in bridges
    assert "its head from the bridge's own law at that flow, solved exactly" in bridges
    # the trigger as built: any singular step on which a bridge step is available (the slice's
    # review, W1: the fuzz solves that run again met theirs in runaway iterates)
    assert (
        "an inner solve met a singular step on which a bridge step is available (such a step, or "
        "any other singular step on which one is: the 6 fuzz solves that run again with the "
        "default OpenBLAS kernels met theirs in runaway iterates, at flows of 1e6 m³/s and more)"
    ) in bridges
    assert "the 6 fuzz solves that run again met" not in bridges  # R-8: the kernels' count
    assert "Of 903 such test networks, 168 did not converge on 1.6.6 and all now converge" in (
        bridges
    )
    # the closed forms of the 168 themselves, not the worst over the 735 that converged before
    # (the slice's review, W2)
    assert (
        "(no flow and every EGL exactly the reservoir's 10 m before a plug; before an assigned "
        "flow, its flow exactly and its heads within 1.84e-16 relative of the closed form)"
    ) in bridges
    assert "7.3e-11" not in bridges
    assert "none of the 735 that converged changed" in bridges
    # the design review's change 1: a failed re-run's message, and only then
    assert (
        "a check valve facing the wrong way or an active PSV beyond the valve now reads 'no "
        "reservoir or reference node reaches"
    ) in bridges
    # ... an FCV's as built (the slice's review, W3)
    assert (
        "an FCV beyond it, whose 1.6.6 message gave its own reason and then the singular step, now "
        "gives its own reason alone"
    ) in bridges
    # ... as reliable as 1.6.6's loop (the slice's review, C2-2)
    assert (
        "That reason is the status rules' own, as reliable as 1.6.6's loop, which can end on a "
        "false 'no steady state' where a control was closed by its failed-solve fallback (two PRVs "
        "in series before nearly closed valves)"
    ) in bridges
    # ... and neither stands on a rule decided within round-off, nor with pressures that overflow
    # (the slice's review, F1, F2 and F3)
    assert (
        "Neither the run again's answer nor its reason stands where a status rule on its way was "
        "decided within the round-off of the EGLs at its element's ends"
    ) in bridges
    assert "converged closed with the other path carrying the whole 0.05 m³/s" in bridges
    assert "nor a converged answer whose pressures are not finite numbers" in bridges
    assert "otherwise the first run's message stands, word for word" in bridges
    # ... the rule that decides a pump at the closed tie, and none of a search's solves at fixed
    # flows (the merge review of slices A and C, findings 1 and 2)
    assert (
        "The rule so checked is the one that decides the element's status: for a pump re-opened "
        "at the closed tie, its rule with the tie decided, which re-opens it within the tie's "
        "band"
    ) in bridges
    assert (
        "a pump at the closed tie of levels typed 5.711 m and 25.411 m, whose difference is one "
        "ulp above its 19.7 m shutoff head, beside a gate at Cv 1e-6 before a plug, which ended "
        "not converged, now converges with the pump at 0.00885 m³/s, as with the gate open"
    ) in bridges
    # ... and a closed rising pump whose own rule at its tie is decided within round-off, where
    # its run ends with it running from its search's crossing (the review of the merge review's
    # fixes, F1 and F2; the exact tie the fixes still counted is now so decided)
    assert (
        "a closed pump on a curve rising at zero flow whose own rule is decided within the "
        "round-off, the head across it within the tie's band either way, is not counted where "
        "the run ends with it running from the crossing its search found, which decides such a "
        "tie whichever way its own rule went"
    ) in bridges
    assert (
        "and so do levels typed one ulp below, at or above the shutoff head and exact ties, "
        "where the pump runs from its search's crossing; where it was retried and searched and "
        "then closed again at its tie, which a pump searched before is not re-opened from, it "
        "is still counted and the first run's message stands"
    ) in bridges
    assert "a pump that its own rule re-opened at an exact tie is still counted" not in bridges
    assert (
        "the rules of the search's solves at fixed flows, a hypothetical state's with the pump's "
        "flow fixed, are not checked, only their counts kept"
    ) in bridges
    assert (
        "whose search's solves put EGLs of -1.1e15 m at the check valve, now converges, the pump "
        "at zero flow to within the stop test"
    ) in bridges
    # counts, but for the deadline's (the slice's review, C2-4 and W4): every run, with how many
    # (the merge review's nit: a run replaced by the chain and the run again both counted)
    assert (
        "Iteration counts include every run of the loop, the first run's and the run again's "
        "(each one to three: the run from a crossing, as on 1.6.6 and as on 1.6.5), as the methods "
        "item says with how many, except where the request's time budget runs out during the run "
        "again, where the first run's answer keeps its own counts."
    ) in bridges
    assert "Iteration counts include both runs" not in bridges
    # what still fails, the design's and the measurement's (§5: recorded)
    assert "two nearly closed valves in parallel into one dead part" in bridges
    assert "c = 1e240 and 1e274 s²/m⁵" in bridges
    assert "some of which converge with one OpenBLAS kernel and not with the other" in bridges
    # the deadline's price (the design review's change 3), as measured once the bridge step's
    # part sums were one product and the PRV couplings' flows taken in order (the slice's review,
    # C2-1), with its spread on a shared host (W5), and multiplied over a request's solves (F4)
    assert "where the budget runs out during it, the first run's answer stands" in bridges
    assert "it took about 0.3 s in the fuzz profiles" in bridges
    assert (
        "and at most about 3.6 s on constructed networks of up to 999 components with up to 350 "
        "PRVs (measured on a shared 4-CPU host, three runs on each OpenBLAS kernel: 2.5 to 3.6 s "
        "where the run again ends at its iteration limit of 1000, 0.05 to 0.27 s where it "
        "converges)"
    ) in bridges
    assert "at most 4.7 s" not in bridges
    assert "a solve near the request's time budget can now run out of it" in bridges
    # the fuzz census by kernel (the records review of the solver limits, R-8: proof-fuzz §3.4 and
    # §5.4, +95 to +138 on 6 seeds with SkylakeX's kernels, +111 to +140 on 5 with Haswell's)
    assert (
        "where 6 failing solves with the default OpenBLAS kernels (5 with the Haswell ones) run "
        "again, fail again and keep their message (95 to 138 and 111 to 140 more Newton "
        "iterations)"
    ) in bridges
    assert "(95 to 140 more Newton iterations)" not in bridges
    # ... bounded per request (the slice's review, F4, decided at the merge of slices A and C,
    # test_rerun_bound), and since F4-F1 finer: the bound ends once a request's failed runs again
    # outnumber its converged ones by two (or one runs out of time), a bare call has a bound of
    # its own, a point outside the window takes none and a held-open state or a duty's first
    # start always may (docs/proposals/solver-limits.md §10, 'F4-F1')
    assert (
        "Within one API request that solves many times (a system curve's points, a pump group's "
        "curves, a goal seek's trials, /solve's own system curves), and within one such call "
        "outside a request (the corpus comparison and its dumps), once the runs again without a "
        "converged answer that stands outnumber those that converge by two, or one runs out of "
        "the request's time budget, the later solves are not run again and keep their first "
        "run's answer, as the pump trace's 'System curve:' note and the group's and the goal "
        "seek's methods items say; a run again that converges stops none; a point of a system "
        "curve beyond its flow limit or below its floor, which no steady state carries, is not "
        "run again at all; a solve with FCVs held open at a limit point, or a group system "
        "curve's first start at its duty, is run again wherever it fails so and is not counted, "
        "a point's held-open solves, once the bound has ended, only until one of them has failed "
        "so; and a group system curve's case and duty solves, which its pump's own curve does not "
        "solve, are not counted either, so that a station of one pump gives its pump's "
        "/system-curve bit for bit at every flow of its grid but the duty's own."
    ) in bridges  # D21's parity, the duty's own flow excepted (the final gate of the solver limits)
    # the review of F4-F1: "counts for neither" (RB-9), held-open solves without end (F-2), and
    # the group's case and duty counted (F-1) are gone
    assert "and counts for neither" not in bridges
    assert "a request that solves many times runs again at every failing solve" not in bridges
    assert "its /system-curve took 0.38 s on 1.6.6 and the whole 45 s here" not in bridges
    # F4's words, which F4-F1 replaces: the first failure ended the bound, and a call outside a
    # request ran again wherever it failed
    assert "once a run again has ended without a converged answer that stands" not in bridges
    assert "a solve outside a request (the corpus comparison) runs again wherever" not in bridges
    # that comb as built, R1, the pump, a tee, R2, V0, 100 × (tee, gate, plug) and the assigned
    # flow, and the points the deadline left, 25 on the review's run and 26 on the integrator's
    # (a shared host's timing); then with the bound as F4-F1 built it, three runs on each kernel
    assert (
        "Running again at every failing solve, a comb of 100 nearly closed gates behind one, 306 "
        "components, at Maximum iterations 1000, took the whole 45 s of its /system-curve, 25 or "
        "26 of its 41 points not computed (0.38 s on 1.6.6); it now runs again twice and answers "
        "every point with its reason in 4.7 to 5.0 s (0.9 to 1.0 s with OpenBLAS's Haswell kernel)."
    ) in bridges
    assert "305 components" not in bridges
    assert "it now runs again once" not in bridges
    # F4-F1's price, measured: where runs again alternate (the design's W2 and W2big, a comb of
    # 2 gates at Cv 1e-6 beside a chain of open valves, Haswell's kernel; F4's numbers measured
    # on de2df0f)
    # and on a small plain network (the review of F4-F1, F-3: F4's comb of 3 gates at Cv 1e-10
    # before its assigned flow, Haswell's kernel, measured on de2df0f and the fixed tree), its
    # words saying "a head" where F4 answered every point, 3 of them with a head (RB-3); that
    # comb is R1, the pump, a tee, R2, V0, 3 × (tee, gate, plug) and the assigned flow: 15
    # components (as the comb of 100 is 306), not the review's 14 (F4-F1's integrator)
    assert (
        "Where a request's runs again alternate, one failing and the next converging, every one "
        "of them is run: with OpenBLAS's Haswell kernel a comb of 3 such gates at Cv 1e-10 "
        "before the assigned flow, 15 components, gives a head at all 41 points of its "
        "/system-curve, of /solve's curve and of its pump group's system curve in about 30 s a "
        "request, where stopping at the first failure gave 1, 0 and 0 heads in about 1 s, so "
        "that two such pumps in one /solve would reach the 45 s budget; a comb of 2 such gates "
        "beside a chain of 300 open valves gives a head at all 41 points of its /system-curve "
        "in about 29 s, where stopping at the first failure gave 3 heads (the other 38 not "
        "converged) in 2.7 s, and with 600 valves it reaches the 45 s budget with 32 of its 41 "
        "points with a head and 9 not computed, where stopping at the first failure gave 3 "
        "heads in 4.7 s."
    ) in bridges
    assert "answered 3" not in bridges
    assert "14 components" not in bridges
    # the held-open states' price, bounded per point once the bound has ended (F-2, RB-5:
    # reviewer A's held_K20_comb10, Haswell's kernel, measured on de2df0f and the fixed tree)
    assert (
        "A limit point's states with FCVs held open, which the bound does not count, run again "
        "where they fail so, once the bound has ended only until one of them has failed so: "
        "with 20 FCVs across the cut, beside a comb of 10 such gates at Cv 1e-9, its "
        "/system-curve takes about 8 s with Haswell's kernel where stopping at the first failure "
        "took 5.2 s, its limit point not converged on both."
    ) in bridges
    # ... and the bound's price, measured: later points whose own run again would converge
    # (slice A's family networks beside a plugged gate, every 15th; the review's comb with plugs
    # at its end, exp4_syscurve's '100 1e-9 1000 41', and the combs before an assigned flow,
    # measured on both kernels and on 1.6.6's c0f9594), which F4 kept at 1, 2, 3 or 5 heads
    assert (
        "The bound can still leave a later solve without the converged answer its own run again "
        "would give, where the runs again before it failed more often than they converged by "
        "two: one of the 15,662 /system-curve points of slice A's family networks beside a "
        "plugged gate (every 15th), and F4's combs before a plug where two failing points come "
        "before the first converging one: of 42 such combs (1 to 40 gates at Cv 1e-5 to 1e-10), "
        "4 keep 0 or 1 of their /system-curve's 41 heads with SkylakeX's kernel where running "
        "again at every point keeps 3 to 39 (112 heads in all), and 6 keep 0 to 3 with "
        "Haswell's where it keeps 23 to 40 (210); stopping at the first failure lost them "
        "through the app too, and a call outside a request, which ran again at every failing "
        "point, now loses them as the app does. The comb of 100 nearly closed gates with plugs "
        "in place of "
        "the assigned flow, whose /solve converges on its run again, keeps every head that "
        "running again at every point gives (41 of its /system-curve's 41 points with SkylakeX's "
        "kernel, 40 with Haswell's), where stopping at the first failed run again kept 1 and 2, "
        "and combs of 1 or 2 such gates before the assigned flow keep all 41 where that kept 1, "
        "3 or 5; none of these points has a head on 1.6.6."
    ) in bridges
    assert "keeps a head at 1 of its /system-curve's 41 points" not in bridges
    # SB-2: the facts of a plain singular step
    assert plain_singular.startswith(
        "Where a Newton step's matrix is singular and no weight lost in rounding is found"
    )
    assert "on 1.6.6 read 'the linear system could not be solved (singular matrix)' alone" in (
        plain_singular
    )
    assert (
        "the smallest share of a sum is the weight of 'VB', 0.248 units in the last place of the "
        "sum of the other weights at its end (a slope of 9.08e+15 s/m² at a flow of -0.000589 "
        "m³/s); the largest flow of that iterate is 0.00104 m³/s, in 'L2'"
    ) in plain_singular
    assert (
        "singularStepWeakestAt, singularStepWeakestShare, singularStepLargestFlowAt and "
        "singularStepLargestFlow, finite values only"
    ) in plain_singular
    # SB-3: a check valve whose cracking head is not a finite number
    assert cracking.startswith(
        "An active check or stop-check valve whose cracking head Δp_c/(ρ g) is not a finite number"
    )
    assert "now starts closed and stays closed" in cracking
    assert "On 1.6.6 it started open and the solve stopped at its first iterate" in cracking
    assert "gives no crackingHead" in cracking
    assert "its ISOLATED_SECTION flag splits in two, as for a valve locked closed" in cracking
    # SB-4: the held head's note, and the trace's words
    assert held.startswith("Where a solve ends not converged and an active PRV's or PSV's")
    assert "the solve with it active diverged" in held
    assert "on 1.6.6 only the closed state's 'no reservoir … reaches …' was given" in held
    assert "the final reason, which is unchanged" in held
    # ... only where the setpoint's pressure head can be the cause (the slice's review, C2-3, F5)
    assert (
        "the pressure head p/(ρ g) of its setpoint not a finite number or above half the largest "
        "floating-point number in magnitude"
    ) in held
    assert (
        "A held head that overflows only through its velocity head at a flow that ran away names "
        "nothing."
    ) in held
    assert "states its status rule's bound in words" in held
    # OP-1/OP-2: the reading at a reported flow of 0
    assert reading.startswith("An orifice plate whose flow is reported as 0 while")
    assert "Δp = ρ g h (1 − β⁴)/((C_M β²)((C_M β²) K))" in reading
    assert "now reads 97,952.95 Pa where it read null" in reading
    assert "reads 97,757.04 Pa where it read 0 Pa" in reading
    assert "flagged CORRELATION_OUT_OF_RANGE for reverse flow" in reading
    assert "a plate on a dead-end link reads 0" in reading
    assert "every reading at a non-zero reported flow is as before" in reading
    for item in (bridges, plain_singular, cracking, held, reading):
        # no text prints inf or nan (CLAUDE.md D10)
        assert not re.search(r"\b(inf|nan|infinity)\b", item, re.IGNORECASE), item
    # Slice B-engine (§6.1): one move test for every vertical, worded as the review asks (a
    # control valve of any of the three kinds, claimed only where nothing bounds the move); the
    # layouts it admits; the move budget, per point, the moves counted as sets (the review of
    # B-engine, F4), their cost and the request's budget (BE-COST), the order nearest the pump
    # first (BE-ORDER, F1) and a switch withdrawn past it (BE-ADV-3); the Crane band
    # (BE-ADV-2) and the FCV of setpoint 0 (BE-J2); the component-order fix, where it shows
    # (F5); what it refuses, measured, the over-claim apart (F4); the switch's history (F3);
    # and the duty check's words at a switch it keeps
    assert verticals.startswith(
        "System curves: one move test now decides every vertical, every head on one side of a "
        "point's holding at its flow. A control valve (FCV, PRV or PSV) at its switch is "
        "claimed only where nothing bounds the move: where the pressure it frees, held active, "
        "can move any distance with no element changing its status; at the flow limit, so are "
        "the elements across the cut, closed."
    )
    assert "bounds the move only where its own rule would change" in verticals
    assert "(on 1.6.6 such a part counted as fixed)" in verticals
    assert "only the parts of the pump's ports that the cut or the valve frees move" in verticals
    assert "once everything has been shown to move up to that setting" in verticals
    assert "after which a part dragged along only by that side stays put with it" in verticals
    assert (
        "The elements nearest the pump are met first, whatever order the project lists them in, "
        "and each set of such valves that may have reached its setting on the way is checked (so "
        "every order in which they may reach their settings is), up to "
        f"{MOVE_CHECKS} moves for a point: n PRVs in series take n + 1, n zones of one off a "
        "header 2^n and k zones of m in series (m + 1)^k; past that the move counts as bounded "
        "and the point keeps its head"
    ) in verticals
    assert (
        "(at a control valve's switch, which 1.1.0 to 1.6.6 claimed, a true vertical is withdrawn "
        "so: 9 zones of one behind an FCV)"
    ) in verticals
    assert (
        "Each move checks each link a bounded number of times and checks the request's time "
        "budget, so a point whose budget runs out in the test is not computed"
    ) in verticals
    assert "each order in which such valves may reach their settings" not in verticals
    for layout in (
        "pockets (a dead end behind a PRV open at zero flow)",
        "PRVs or PSVs held at their setting (a standby fed through a PRV and a check valve)",
        "relief valves at their set difference (a relief valve and a check valve",
        "standby pumps between the same headers as the duty",
        "open PRVs or PSVs that turn active on the far side",
        "a triple check valve",
        "a standby pump with its foot and discharge check valves",
    ):
        assert layout in verticals
    assert "so it reopens against a lower head as a check valve does" in verticals
    assert "where 1.6.6 left it closed" in verticals
    assert "each of which kept one head on 1.6.6" in verticals
    # ... measured on B-engine's build: B-bounds' least cut then changed some of their limits
    # (the records review of the solver limits, R-7: 146 verticals on 31c0180, 155 merged)
    assert (
        "in the design's 1,500 random networks, measured on B-engine's build (before B-bounds' "
        "least cut changed some of their limits), 30 limit points became verticals"
    ) in verticals
    assert (
        "(heads 0.05, 1, 10, 100 and 1,000 m above holding, scaled for heads above 1,000 m, none "
        "0.05 m or 1 m below)"
    ) in verticals
    assert "every head from 0.05 m to 1,000 m above holding" not in verticals
    assert "none of the 146 verticals claimed there is false" in verticals
    # BE-ADV-2: a Crane leg at zero flow holds the line within its band
    assert (
        "The test of heads below now takes a tee's or wye's branch leg that passes no flow "
        "beside a flow through its branch (Crane's loss model, a tee's default) to hold the line "
        "anywhere in its zero-flow band"
    ) in verticals
    assert "a foot is claimed only where the line leaves every such band within D6" in verticals
    assert "Random seed 20707's limit point" in verticals
    assert "unit_network_b's and unit_network_c's PU9" in verticals
    assert "keep their heads so, as do their one-member groups' limit points" in verticals
    # BE-J2
    assert (
        "An FCV of setpoint 0 open at zero flow across the cut is no longer taken to reopen "
        "against a lower head"
    ) in verticals
    assert "the skeptics' network J2" in verticals
    assert (
        "(its limit point solved alone, where the limit lies between those flows, does not "
        "converge in either order, as on 1.6.6)"
    ) in verticals
    assert "gives the vertical in either order" in verticals  # B2-4: the order dependence fixed
    assert "(the review's network ORD2:" in verticals
    assert "a network whose point at the flow limit, where that is one of the curve's" in verticals
    assert "about 7.9 m in the skeptics' network Q3" in verticals
    assert "where 1.1.0 to 1.6.6 claimed every higher head (at a limit point from 1.6.2)" in (
        verticals
    )
    assert "where 1.6.2 to 1.6.6 claimed" not in verticals
    assert "at an FCV of the cut held open at the limit, that state's head" in verticals
    assert "2 limit points of those 1,500 random networks (B-engine's build)" in verticals
    # 253,833 is 1.6.6's count of /system-curve points over the corpus (and B-engine's, measured
    # on 31c0180); B-bounds' item takes 13 limit points away and adds 10, so the final tree has
    # 253,830 (the branch's proofs, proof-corpus F1): the count is named as 1.6.6's.
    assert (
        "1 /system-curve point of 1.6.6's 253,833 (fuzzfc_10640 PU11's limit point, and its "
        "one-member group's) and 2 one-member pump-group duty points (fuzz_2237 and its copy "
        "unit_seed2237); fuzz_2970's duty point, an over-claim, is withdrawn (a head 17.95 m "
        "above it does not hold)"
    ) in verticals
    assert "point of 253,833" not in verticals
    assert (
        "'a control at its switch: heads from the curve's up to at least the duty's hold'"
    ) in verticals
    assert "(down to, where the valve's heads lie below)" in verticals
    assert (
        "does not agree (fuzz_2237, unit_seed2237 and fuzz_2970, which agreed on a vertical part "
        "on 1.6.6)"
    ) in verticals
    # The merge of B-engine with slices A, C and F4 (solver-limits.md §10): a check the kept
    # switch words solves no first start, so the allowance and the bound count only the solves
    # the curve's points use (test_system_curve_move_engine.py).
    assert (
        "the duty's first start alone, from the case's own state, which words only a "
        "disagreement with no valve kept, is then not solved, so that the curve's search "
        "allowance, and its methods item, count only the solves its points use (the bound on "
        "the run again counts no first start)"
    ) in verticals
    # since F4-F1 the bound counts no first start, so it is no reason (the review of F4-F1, RB-2)
    assert "allowance and the request's bound on the run again, and their methods" not in verticals
    # Slice B-bounds (§6.2): the least cuts (B1-1), the floor's vertical (B1-3) and 'both' (B1-2,
    # B1-4), what each did before, the conservative refusal and the duty check
    assert bounds.startswith(
        "System curves: the flow limit is now the least cut, the most flow any steady state "
        "carries through the pump (a maximum flow on the same capacities, found exactly: the "
        "network's ways unlimited both ways joined, then Dinic's blocking flows), and its floor "
        "the least that the assigned flows need through it; 1.6.2 to 1.6.6 tried two cuts, at the "
        "pump's sides, an upper bound but not the most (a lower bound but not the least)."
    )
    assert "Where one of those two cuts is the least the bound is as before." in bounds
    assert "pass at most 0.002 m³/s, where 1.6.6 quoted 0.011 m³/s" in bounds
    assert "every head at or above 8.0327 m holding" in bounds
    assert "a demand behind a PRV or behind a fill check valve now sets a floor" in bounds
    assert "every head at or below its own holding (openHeadBound 'upper'" in bounds
    assert "its message says 'at this flow, the floor, '" in bounds
    assert "/solve's duty, 17 m below it on the overflow's case, lay off the curve" in bounds
    assert "any head holds: openHeadBound 'both', a new value" in bounds
    assert "'at this flow, both the flow limit and its floor, '" in bounds
    assert (
        "read from the point's own solve and then from one with the FCVs of both cuts held open "
        "together, each state only where none of those FCVs passes more than its setpoint"
    ) in bounds  # the point's own solve first (the review of B-bounds, BB-API-3)
    assert "the skeptics' network H2" in bounds
    assert "where 1.6.3 to 1.6.6 kept one head or said that the statuses do not converge" in bounds
    assert "though every head holds there (a true vertical lost" in bounds  # the refusal
    assert (  # an FCV at its setpoint may throttle (the review of B-bounds, BB-API-2)
        "An FCV passing exactly its setpoint is taken as free to throttle as the head across it "
        "rises, so heads on the other side of a one-sided vertical's foot hold too where it "
        "feeds a fixed demand or a pocket: the point keeps its head"
    ) in bounds
    assert "A pump group's system duty check agrees on any rise at a 'both' point" in bounds
    assert (
        "and on a floor's vertical where the duty's rise lies at or below its foot, within 0.5 % "
        "of the rise or 0.01 m, whichever is looser (1.6.2's rule;"
    ) in bounds
    assert "The bounds of a pump are computed once per request" in bounds
    # The merge of B-bounds with slices A, C and F4 (solver-limits.md §10): the held-open state is
    # solved only where the point's own solve shows no ray each way (PO-1), and once at a point
    # where the held-open switch holds the same FCV (PO-2), so the allowance and the bound count
    # only the solves the curve's points read (test_system_curve_bounds.py)
    assert (
        "The state with the FCVs of both cuts held open is solved only where the point's own "
        "solve shows no ray each way, and once at a point where the held-open switch then holds "
        "the same FCV, so that the curve's search allowance, and its methods item, count only "
        "the solves its points read, each once (the bound on the run again counts none of them "
        "toward its end)."
    ) in bounds
    # since F4-F1 a held-open solve is not counted (the review of F4-F1, RB-2)
    assert "the request's bound on the run again, and their methods items" not in bounds
    # ... and what each supersedes, quoted from its entry: 1.6.2's words on a cut that is not the
    # least, and 1.6.3's vertical at the limit alone with its refusal at a floor equal to it
    earlier = {e["version"]: " ".join(e["changes"]) for e in METHOD_CHANGELOG}
    superseded_1_6_2 = "where the cut is not the least, no steady state carries that flow either"
    superseded_1_6_3 = "as where the limit's floor is the same flow"
    assert superseded_1_6_2 in earlier["1.6.2"]
    assert superseded_1_6_3 in earlier["1.6.3"]
    assert f"This supersedes 1.6.2's '{superseded_1_6_2}': the cut is now the least." in bounds
    assert (
        "This supersedes 1.6.3's vertical at the flow limit alone ('lower') and its refusal at a "
        f"floor equal to the limit ('{superseded_1_6_3}'), where the point kept one head."
    ) in bounds
    # ... measured over the corpus (the slice's dumps against B-engine's tree)
    assert (
        "In the corpus the bounds of 87 of 5,244 pumps tighten (58 limits, 51 of them to zero or "
        "below, and 40 floors), the reason or message of 2,670 /system-curve grid points changes "
        "and no head does"
    ) in bounds
    assert "13 limit points become 'upper' (12 that had a head), 3 'both'" in bounds
    assert "1 'lower' (fuzzfc_10693 PU7, at 501,143 m)" in bounds
    assert "each shown by fixed-level probes" in bounds
    assert "10 one-member pump-group duty checks that disagreed on 1.6.6 agree" in bounds
    # ... and over every pump of the corpus (the slice's measurement against B-engine's tree)
    assert (
        "Over every pump of the corpus (5,203 projects, 6,185 pumps), the system curves of 97 "
        "pumps in 77 projects differ, and no grid flow, head or range does"
    ) in bounds
    assert (
        "of their limit points, 7 that found no steady state and 6 that did not converge go, 8 new "
        "ones do not converge and 3 that did not converge move with their bound"
    ) in bounds
    assert "a two-pump station's limit point (fuzzaf_20341, PU1 and PU7) becomes 'upper'" in bounds
    # Slice B-closed (§6.3): a point at a bound whose cut the rules close from every start, held
    # (the anchor probe), what it said before, what is claimed and refused, the FCV of setpoint 0
    # in the move test (BC-R13), the words (BC-R5), the request's allowance (BC-R1), /solve's
    # curves (BC-R2) and the order (BC-R3), and the corpus's changes
    assert closed.startswith(
        "System curves: a point at the flow limit, or its floor, whose cut passes nothing and "
        "whose solve converges from no start (the status rules close the cut, and nothing fixes "
        "the pressure on one side of the pump, where the forced and assigned flows meet: the "
        "skeptics' networks E, J, J2 and G2b) said that it did not converge, on 1.6.6 and in the "
        "items above."
    )
    assert (
        "That side of the pump is now held at fixed levels as a reservoir would hold it, each a "
        "solve from the initial state with no search for a first crossing and no run again, a "
        "level where it passes no flow being a steady state of the network"
    ) in closed
    assert "'both' where it shows the other way too and no level tried failed" in closed
    # the open head in words, no undefined notation (the second review of B-closed, W10: it
    # said "2 h(0.02 m³/s, 10 m) = 1.2009 m")
    assert "with the open head twice the loss of one 10 m pipe at 0.02 m³/s, 1.2009 m" in closed
    assert "h(" not in closed
    assert "J2 in every component order with either OpenBLAS kernel" in closed
    assert "found by halving to within 0.5 % of the head or 0.01 m" in closed
    assert "(G2b at 7.676 m, its closed form" in closed
    assert "the review's network ORD2" in closed
    # ... what of the B-engine item it supersedes, quoted from that item
    for quoted in ("keeps that head", "does not converge in either order, as on 1.6.6"):
        assert quoted in verticals
        assert f"'{quoted}'" in closed
    assert "one-sided at a floor equal to the limit (both sides may move there)" in closed
    # a level that ends without converging does not fail where the loop closed, beside the held
    # side's assigned flow, an element that the flow would open
    # (the second review of B-closed, BC2-A1: the built probe read the loop's own end, an FCV it
    # closed beside the supply it passes, as a failing level and claimed false feet)
    assert (
        "where a level ends without converging for a cause outside the held side, or with an "
        "element closed between the held side's assigned flow and a fixed level that the flow "
        "would open (a check or relief valve, a pump, an FCV of a setpoint, a PSV holding its "
        "inlet or a PRV its outlet on the flow's side)"
    ) in closed
    assert "past 64 such solves in a request" in closed  # BC-R1: per request, ANCHOR_SOLVES
    assert "or in a solve's own system curves, which keep only heads" in closed  # BC-R2
    assert (  # BC-R3
        "the held solves of a request run after every other point of it, so their time leaves "
        "no other point not computed, and a deadline met among them leaves its point not "
        "converged"
    ) in closed
    # ... and F4-F1's bound on the runs again neither counts them nor leaves them out (the merge
    # of B-closed and F4-F1: run with ``bridges`` given, they take no step 4, their role
    # 'finding'; test_system_curve_closed_cut's probe tests)
    assert (
        "leaves its point not converged; taking no run again, they are neither counted toward "
        "the bound on the runs again with bridge steps of their request or call nor left out by "
        "it once it has ended."
    ) in closed
    assert (  # BC-R13: beyond J and J2, and the converged points it turns into 'both'
        "The move test now takes an FCV of setpoint 0 to pass nothing whatever the heads at its "
        "ends (closed against a reverse head, active at zero flow against a forward one)"
    ) in closed
    assert "in 47 of 5,000 of the review's random networks" in closed
    # and /solve's own curves lose such a head (the second review of B-closed, BC2-A4)
    assert (
        "a solve's own system curve, which keeps only heads, loses such a head where it kept one "
        "(J and J2 with D1 at 0.024 m³/s, one of its flows, in 3 and 4 of 8 component orders)"
    ) in closed
    assert "each with its old head as the open head" in closed
    assert "The words of a 'both' point name one element as 'it', where they said 'them'." in closed
    assert (
        "fuzzaf_20463 PU1 ('lower' at -64.362 m, FCV7), fuzzaf_20664 PU7 ('lower' at 0.0043 m, "
        "CV5) and fuzzaf_20256 PU12 ('upper' at its floor, -24.896 m, CV6 and PU8) change"
    ) in closed
    assert "the one-member pump-group duty checks of 20463 and 20664 now agreeing" in closed
    assert "and no grid point changes" in closed
    assert "fuzzaf_20412 PU1, where every head holds but the move test cannot show it" in closed
    assert "keeps 'not converged'" in closed
    # every claim certified; the second review's false feet refused (BC2-A1), and what that costs
    assert (
        "(246 and 497) and the build's measurement (752) is shown by fixed-level probes and /solve "
        "pins"
    ) in closed
    # ... the 11 found with the default OpenBLAS kernels; with Haswell's one of them, gen_rb 4740,
    # claims its true foot, 55.1908 m, pinned by /solve (the integration of B-closed: "keep 'not
    # converged'" said it of all 11 on either kernel)
    assert (
        "a second review's 5,000 random networks gave 11 false feet, each a supply passing an FCV "
        "set to its flow whose held levels the loop ended with that FCV closed: a level so ended "
        "no longer fails, and those points, with 10 true claims of the reviews' random networks "
        "whose levels the loop ended so too, keep 'not converged' (with Haswell's OpenBLAS "
        "kernels one of the 11 claims its true foot instead), every other claim unchanged."
    ) in closed
    # Nothing else changes: solved values change only as the items above say: for the pumps of
    # slice A's item, the solves of slice C's that converge or read anew, and the system-curve and
    # pump-group points, bounds and duty checks of slices B-engine's, B-bounds' and B-closed's,
    # the three items above. One assertion holds both sides' opening words (the merge of
    # B-bounds: slices A and C's list of the items that change values, with B-bounds' "bounds");
    # since B-closed, whose item came between them, "the three items above" where it said "the
    # two items above" (its premise, two system-curve items, changed: rewritten, every other word
    # kept).
    assert unchanged.startswith(
        "Apart from the items above that change values (the pumps searched from a first crossing, "
        "the solves that now converge with bridge steps, the check valves whose cracking head is "
        "not a finite number, the plates' readings and their reverse-flow flag at a reported flow "
        "of 0 and the system-curve and pump-group points, bounds and duty checks of the three "
        "items above), words only: where no search finds a crossing from which the solve converges "
        "and no run again with bridge steps stands, no flow, head, pressure, status, flag code or "
        "flag detail of a solve changes, but the NOT_CONVERGED details of a singular step that "
        "names no lost weight,"
    )
    assert (
        "the system-curve and pump-group points, bounds and duty checks of the three items above)"
    ) in unchanged
    assert "of the two items above" not in unchanged
    # A system-curve or group-curve point's words follow the items above (D4b, measured on one
    # /system-curve point); its values, reason code and component list do not change, apart from
    # the search its solves take as a solve does, its run again with bridge steps and the
    # verticals and bounds of the two items above.
    assert "nor any value, reason code or component list of another point" in unchanged
    assert (
        "(whose solves at each flow search such a pump, up to the curve's allowance, and run "
        "again with bridge steps, up to the request's or the call's bound, as a solve does"
    ) in unchanged
    assert "up to the request's bound, as a solve does" not in unchanged  # F4-F1
    # ... and a point solved from a searched point's state can differ by convergence-level noise
    # (the branch's proofs, proof-corpus F2: unit_parallel_50647 PU2's /system-curve points move
    # from slice A's first commit on; point 0's solve searches PU1, and the later points, which
    # search nothing, start from its state), the same answer; by kernel and beyond the corpus
    # (the records review of the solver limits, R-3 and R-12: with the Haswell kernels PU2's
    # points 0 to 4 and the two-pump group's default range, one ulp; in slice A's families, the
    # verifier's 2,304 projects, up to 1.07e-9 m, 3.49e-11 relative)
    assert (
        "as a solve does; a point solved from such a searched point's state, as each point starts "
        "from its neighbour's, can differ from 1.6.6 by convergence-level noise, the same answer "
        "(in slice A's family networks up to 1.1e-9 m, 3.5e-11 relative; in the corpus only in "
        "its last bits, at most 2.8e-15 relative in head and 6.1e-16 in NPSHa: unit_parallel_50647 "
        "PU2's /system-curve points 1, 3 and 5 with the default OpenBLAS kernels, 1 to 4 with the "
        "Haswell ones, which search nothing, beside its point 0, whose solve searches PU1, its "
        "one-member group's likewise, and with the Haswell kernels its two-pump group system "
        "curve, whose default range moves one ulp, 36 of its 42 flows by one ulp and 12 heads by "
        "at most 2.8e-16 relative))"
    ) in unchanged
    assert "can differ from 1.6.6 in its last bits" not in unchanged
    # ... but the searches' time can run a request out of its budget (ADVERSARIAL-2), and so can
    # the runs again's (slice C, SB-1: a failed one costs up to about 3.6 s, the request's or the
    # call's bound stops later ones only once failed ones outnumber converged ones by two, and
    # runs again that converge are not bounded; the merge of slices A and C, F4-F1), and so can
    # the move tests' of slice B-engine's item (BE-COST: a /solve of 8 PRV zones and 965 pockets
    # 3.8 s, 2.3 s on bcdc71d; the merge of B-engine, its integrator),
    # since the merge of B-bounds the two items above, B-bounds' floor running the move test too,
    # and so can B-bounds' exact bounds (BB-API-1: the review's /solve of 330 running pumps 3.6 s,
    # 1.2 s on 31c0180) and its held-open solves at a floor equal to the limit, where a curve
    # reached after the deadline places no limit point (the merge of B-bounds, F-1 and PO-4); since
    # B-closed, whose item came between them, "of the system-curve items above" (its own held
    # solves run last and leave no other point not computed, as its item says)
    assert (
        "except where the time the searches, the runs again with bridge steps or the move tests, "
        "bounds and held-open solves of the system-curve items above take runs the request out of "
        "its time budget (a solve then ends with the budget error, a point of a curve is not "
        "computed, a curve reached after it places no limit point)"
    ) in unchanged
    assert "whose messages change only as the items above say" in unchanged
    # ... and a run from a crossing replaced adds its own counts (TRACEABILITY-2)
    assert (
        "and their iteration counts only by a search's solves and, where the run from a crossing "
        "did not converge and was run again, by that run's too (a message of a solve that does "
        "not converge can then quote about twice as many outer iterations, 61 or 68 where 1.6.6 "
        "quoted 30 or 34)"
    ) in unchanged
    # ... and so does a run again with bridge steps (slice C, SB-1); the branch's proofs
    # (2026-12-17) confirmed the item: every corpus difference from 1.6.6 named by an item, with
    # either OpenBLAS kernel, the /system-curve and group dumps with either since the records
    # review (R-2) and the fix of CR-1, and every fuzz record 1.6.6's
    assert (
        "where 1.6.6 quoted 30 or 34), and by a run again with bridge steps (the corpus "
        "comparison and the corpus /system-curve and pump-group dumps, with either OpenBLAS "
        "kernel; the three fuzz profiles' 9,000 records are 1.6.6's)."
    ) in unchanged
    assert unchanged.endswith(
        "(the corpus comparison and the corpus /system-curve and pump-group dumps, with either "
        "OpenBLAS kernel; the three fuzz profiles' 9,000 records are 1.6.6's)."
    )
    assert "to be confirmed" not in unchanged


def test_the_pumps_section_says_where_a_search_started_a_pump() -> None:
    """Proposal solver-limits.md §4 (method 1.6.7; CLAUDE.md D10): a solve in which a pump's open
    state started from the first crossing of its own head balance has a Pumps item naming it,
    worded to the scan (never an unqualified 'first running point'), with the closed tie's band,
    the halvings, Brent's tolerance, the scan's known limit and the fallback, citing D9 and Brent;
    a solve with no such pump has neither. D9's hump line (2 m + 2 m, R2 31.95 m) is searched at
    its retry; the drooping line at a 28 m rise runs within its shutoff head and is not."""
    from opensolve_pipe.services.solver.status import (
        CLOSED_TIE_HEAD,
        CLOSED_TIE_ULPS,
        SEARCH_HALVINGS,
        SEARCH_XTOL,
    )
    from tests.reference.derivations_messages_a2 import DROOPING, PumpLine

    hump = ((0.0, 30.0), (0.01, 32.0), (0.02, 29.0), (0.03, 32.0), (0.04, 20.0))
    state = solve_project(PumpLine(hump, 31.95, l1=2.0, l2=2.0).project())
    assert state.converged
    [section] = [s for s in state.trace.methods.sections if s.title == "Pumps"]
    [item] = [i for i in section.items if "first crossing" in i]
    assert item.startswith(
        "A fixed-speed pump on a curve that rises at zero flow, retried alone with no pump held "
        "in the same step"
    )
    assert "converged open at zero flow, the only such pump" in item
    # ... with a head across it from the fixed heads (a pump closed off is at no tie)
    assert (
        "its rule then re-opening it within the band for the rest of the solve, each of the "
        "last two counted only with both its sides reached from a reservoir or reference node "
        "through open elements (a pump closed off from them has no head across it and is at no "
        "tie), had its open state solved from the first crossing"
    ) in item
    assert (
        "or, with no such pump, converged closed with the head across it within the closed tie's "
        f"band about its shutoff head, |EGL_d − EGL_s − s² H₀(0)| ≤ max({CLOSED_TIE_ULPS} ulp of "
        f"s² H₀(0), {CLOSED_TIE_HEAD:g} m), a band that holds the round-off of the inputs and of "
        "the linear solve, and genuine offsets below 1e-09 m too, the only such pump, and "
        "re-opened (whether its rule re-opened it may have been decided by that round-off), its "
        "rule then re-opening it within the band for the rest of the solve"
    ) in item
    assert (
        "had its open state solved from the first crossing at the scanned flows: the curve's "
        "points and four equal parts of each rising piece (this solve: PU (retried alone))"
    ) in item
    assert "as for its system curve" in item
    assert f"at most {SEARCH_HALVINGS} times" in item
    assert f"Brent's method refines it to {SEARCH_XTOL:g} × s x_last" in item
    assert "A pump started from rest reaches its lowest stable root" in item
    assert "inside one scanned part are not seen, and a later crossing is used" in item
    assert "solved again without the search and that answer stands" in item
    assert "those at fixed flows included, are counted" in item
    assert "first running point" not in item
    assert sum("decision D9" in r for r in section.references) == 1
    assert sum(r.startswith("Brent, R. P.") for r in section.references) == 1

    plain = solve_project(PumpLine(DROOPING, 30.0).project())
    assert plain.converged
    [section] = [s for s in plain.trace.methods.sections if s.title == "Pumps"]
    assert not any("first crossing" in i for i in section.items)
    assert not any(r.startswith("Brent, R. P.") for r in section.references)


def test_method_1_6_8_entry_says_what_changes_and_what_does_not() -> None:
    """The losses taken from the element's law and their criterion, the values left as they were,
    the system curve's two corrections, the closed trial's record and the duty check's words."""
    assert [e["version"] for e in METHOD_CHANGELOG][-3:-1] == ["1.6.7", "1.6.8"]
    entry = METHOD_CHANGELOG[-2]
    assert entry["date"] == "2026-12-28"
    losses, never_opening, floor, trial, words = entry["changes"]
    assert "is now reported from the element's own law" in losses
    assert "exceeds about 1.13e8 m" in losses
    # the bound, from D7's 1e-7 m and 4 x the machine epsilon of a double, 2^-52
    assert f"{1.0e-7 / (4 * 2.0**-52):.3g}" == "1.13e+08"
    assert "the difference stands everywhere else, bit for bit" in losses
    for kept in ("pressures at the ports", "active control valve", "holding its flow setpoint"):
        assert kept in losses.partition("Not changed")[2]
    assert "no way through" in never_opening
    assert "exact sum of its cut is above zero" in floor
    assert "that state is hypothetical" in trial
    assert words.startswith("Words only:")
    assert "not shown to hold" in words


def test_method_1_6_9_entry_says_what_changes_and_what_does_not() -> None:
    """The held tee leg with no flow, and the forced flow shut in with an assigned flow."""
    assert METHOD_VERSION == "1.6.9"
    assert METHOD_CHANGELOG[-1]["version"] == "1.6.9"
    assert METHOD_CHANGELOG[-1]["date"] == "2026-12-29"
    held_leg, shut_in = METHOD_CHANGELOG[-1]["changes"]
    assert "where the whole tee has no flow" in held_leg
    assert "Answers change only on networks where that happened" in held_leg
    assert "ended not converged" in shut_in
    assert "In a solve only a pump's search for its first crossing" in shut_in
