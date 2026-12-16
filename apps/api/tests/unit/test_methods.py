"""Methods-and-assumptions summary of a solve (design §13): the sections, assumptions and
software versions a deliverable needs."""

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
    closed tie's band and CS-2's offset kept, the scan's limit and the fallback. Slice B-engine
    (§6.1) changes system-curve points: its item says what the one move test admits and refuses,
    what 1.6.6 did, the component-order fix and the duty check's words at a switch it keeps. Slice
    B-bounds (§6.2) changes the curve's bounds and the points at them: its item says that the
    bounds are the least cuts, what 1.6.2 to 1.6.6 took, the floor's vertical, the new 'both', the
    conservative refusal and the duty check. The closing item says that nothing else changes, as
    the corpus comparison is to confirm (its first words name the items above since B-bounds,
    whose premise, one system-curve item, changed). The 1.6.6 entry keeps its words."""
    assert METHOD_VERSION == "1.6.7"
    assert [e["version"] for e in METHOD_CHANGELOG][-2:] == ["1.6.6", "1.6.7"]
    entry = METHOD_CHANGELOG[-1]
    assert entry["date"] == "2026-12-15"
    slow, farthest, statuses, prints, dead_head, first_crossing, verticals, bounds, unchanged = (
        entry["changes"]
    )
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
    # the closed tie (§4 T3): re-opened only within round-off of the shutoff head
    assert (
        "and, where there is none, the only such pump with which it would end closed with the head "
        "across it within round-off of its shutoff head (within max(8 ulp of that head, 1e-9 m)), "
        "where the last bits of the linear solve kept it closed, which is re-opened"
    ) in first_crossing
    assert "On 1.6.6 the retry started from zero flow" in first_crossing  # what it did before
    assert "ran at 0.03168 m³/s with the one and did not converge with the other" in first_crossing
    assert "now runs at 0.01456 m³/s with either" in first_crossing
    assert "which ran at 0.03306 m³/s, now runs at 0.01589 m³/s, its first stable root" in (
        first_crossing
    )
    assert (
        "The curve 30, 32.43, 29.99, 30.71 and 13.88 m at 0 to 0.04 m³/s at speed 0.8 on 2 m and "
        "2 m pipes at a static head of exactly 19.2 m, which ran at 0.02463 m³/s with the AVX2 "
        "kernels and stayed closed at no flow with the default ones, now runs at 0.01454 m³/s with "
        "either"
    ) in first_crossing
    assert "a pump closed 1e-6 m above its shutoff head stays closed at no flow, as on 1.6.6" in (
        first_crossing
    )
    assert "inside one scanned part are not seen, and a later crossing is used (a known limit)" in (
        first_crossing
    )
    assert "it is run again as on 1.6.6 and that answer stands" in first_crossing
    assert "no solve that converged on 1.6.6 fails to converge" in first_crossing
    # ... below the request's time budget only: the search and the second run take time (the
    # design review's cost finding; proposal §4, the chain)
    assert (
        "fails to converge, though the search and that second run take time, and a solve near "
        "the request's time budget can now run out of it;"
    ) in first_crossing
    assert "iteration counts include every run and every solve at a fixed flow" in first_crossing
    assert "Speed-controlled pumps are never searched." in first_crossing
    assert "first running point" not in first_crossing  # worded to the scan (§4)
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
    assert "in the design's 1,500 random networks, 30 limit points became verticals" in verticals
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
    assert "2 limit points of the 1,500 random networks" in verticals
    assert (
        "1 /system-curve point of 253,833 (fuzzfc_10640 PU11's limit point, and its one-member "
        "group's) and 2 one-member pump-group duty points (fuzz_2237 and its copy unit_seed2237); "
        "fuzz_2970's duty point, an over-claim, is withdrawn (a head 17.95 m above it does not "
        "hold)"
    ) in verticals
    assert (
        "'a control at its switch: heads from the curve's up to at least the duty's hold'"
    ) in verticals
    assert "(down to, where the valve's heads lie below)" in verticals
    assert (
        "does not agree (fuzz_2237, unit_seed2237 and fuzz_2970, which agreed on a vertical part "
        "on 1.6.6)"
    ) in verticals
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
    # Nothing else changes: solved values change only for the pumps of slice A's item and the
    # system-curve and pump-group points, bounds and duty checks of slices B-engine's and
    # B-bounds'.
    assert unchanged.startswith(
        "Apart from the pumps searched from their first crossing and the system-curve and "
        "pump-group points, bounds and duty checks of the two items above, words only: where no "
        "search finds a crossing from which the solve converges, no flow, head, pressure, status, "
        "flag code or flag detail of a solve changes,"
    )
    # A system-curve or group-curve point's words follow the items above (D4b, measured on one
    # /system-curve point); its values, reason code and component list do not change, apart from
    # the search its solves take as a solve does and the verticals of the item above.
    assert "nor any value, reason code or component list of another point" in unchanged
    assert "(whose solves at each flow search such a pump as a solve does)" in unchanged
    assert "whose messages change only as the items above say" in unchanged
    assert "and their iteration counts only by a search's solves" in unchanged
    assert unchanged.endswith("(to be confirmed by the corpus comparison).")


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
    assert (
        "or, with no such pump, converged closed with the head across it within round-off of its "
        f"shutoff head, |EGL_d − EGL_s − s² H₀(0)| ≤ max({CLOSED_TIE_ULPS} ulp of s² H₀(0), "
        f"{CLOSED_TIE_HEAD:g} m), the only such pump, and re-opened (whether its rule re-opened it "
        "was decided by the linear solve's last bits)"
    ) in item
    assert (
        "had its open state solved from the first crossing at the scanned flows: the curve's "
        "points and four equal parts of each rising piece (this solve: PU)"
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
