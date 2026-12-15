"""Calculation-method version (GOALS §4.3).

Bump METHOD_VERSION whenever a change could alter any solved result (equations, correlations,
data, tolerances), and describe the change in METHOD_CHANGELOG so that a user reopening an old
link is told what changed and why. Never remove changelog entries.
"""

from typing import TypedDict


class MethodChange(TypedDict):
    version: str
    date: str
    changes: list[str]


METHOD_VERSION = "1.6.7"

METHOD_CHANGELOG: list[MethodChange] = [
    {
        "version": "1.0.0",
        "date": "2026-10-21",
        "changes": ["First release of the calculation methods."],
    },
    {
        "version": "1.1.0",
        "date": "2026-10-22",
        "changes": [
            "Adds speed-controlled pumps (flow setpoint): the setpoint flow is imposed in the "
            "network solve and the speed recovered from the affinity laws, within a minimum and "
            "maximum speed. Flows, heads, pressures and statuses of projects without speed "
            "control are unchanged by it (corpus comparison).",
            "A solve whose pump and valve statuses cycle after a step that changed several of "
            "them at once now changes one status at a time, and goes back to take another change "
            "when it reaches a state again, before it reports that it did not converge. Solves "
            "that converged before give the same results; the methods summary describes the "
            "fallback.",
            "A speed-controlled pump whose flow setpoint is at or above its maximum speed × "
            "x_mono (twice the flow at which its curve's end tangent reaches zero head) is "
            "rejected as a topology issue (CONTROLLED_PUMP_SETPOINT): no speed in its range can "
            "hold that flow, and two limit states would both satisfy the rules.",
            "System curves: a point with no head while the flow has a way through is solved "
            "again from the initial state and then with the control valves open (unless its "
            "flow exceeds what every way between the pump's sides can pass that way, a cut of "
            "FCVs at their setpoints and one-way elements against the flow, where no steady "
            "state carries it), and the first solve with a head is used, so a pump whose way "
            "out is an FCV, PRV or PSV in series "
            "gets a head at every flow the valve passes fully open (before, the zero-flow point "
            "closed the valve and every later point reported no way through), as does a "
            "zero-flow point whose starting state closed a check valve or another pump around a "
            "side of the pump (at zero flow it may also be open, and that state determines the "
            "head; before, the point reported no way through). A point whose "
            "head is undetermined (a side of the pump on a free pressure level, or a control "
            "valve in series at its switch) now has no head, and each point without one says "
            "whether there is no way through, no steady state, an undetermined head or no "
            "convergence; a zero-flow point that had a head against the solver's arbitrary "
            "reference level (a side of the pump on a free level) now has the head another "
            "start determines, or none. Every other point that had a head is unchanged.",
            "System curves: a point at a series FCV's setpoint flow (exactly, or within the "
            "status rules' Qtol, as an evenly spaced range can sample a setpoint) reports its "
            "undetermined head, the FCV being at its switch: a retry that finds a control valve "
            "at its switch is used, as one that finds a head is, and a point whose flow is the "
            "limit of a cut of FCVs is solved with each FCV of the cut held open; before, such "
            "a point could report that no steady state was found, depending on rounding and on "
            "the points before it.",
            "Adds the assigned-flow node: a fixed flow out of (a demand) or into (a supply) the "
            "network at a port, a nodal demand in the network solve, never a fixed-pressure "
            "boundary. A node with a nonzero flow in a part that no reservoir or reference node "
            "reaches through open elements, where the assigned flows do not balance, is reported "
            "as not converged, naming it (balanced flows there are solved, with an undetermined "
            "pressure level; a zero flow is a plug), as is a flow control that alone feeds "
            "assigned flows equal to its setpoint (an undetermined pressure); system curves "
            "count assigned flows in their flow bounds, above and below. Flows, heads, pressures, "
            "statuses and system curves of projects without assigned-flow nodes are unchanged by "
            "it (corpus comparison).",
        ],
    },
    {
        "version": "1.2.0",
        "date": "2026-10-24",
        "changes": [
            "The NOT_CONVERGED flag names where a continuity or energy residual lies "
            "(maxContinuityResidualAt, maxEnergyResidualAt) only where that residual exceeds its "
            "stop tolerance (a residual that is not finite always does), and then the largest "
            "such one; before, it named the node and the link of the largest residuals even when "
            "every residual was within its tolerance or exactly 0 (then the first node or link), "
            "which said nothing about why the solve failed. Where the status and branch-loss "
            "updates keep returning to a state whose solve failed, the convergence report and "
            "the flag give the residuals of that solve, which the message describes; before, "
            "they gave those of the last solve. Only results that did not converge change: in "
            "the corpus of 5,136 projects, the 384 that converge in neither version have no "
            "residual beyond its tolerance, so the 379 of their flags that named a location name "
            "none (the other 5 named none before), and the 17 that end in a failed state report "
            "that state's residuals; their messages are unchanged (corpus comparison).",
            "The energy stop test allows for the round-off of the heads it subtracts: a link "
            "passes when |h(Q) − (H_start − H_end)| ≤ 1e-7 m + 4ε × the largest of |H_start|, "
            "|H_end| and |h(Q)| (ε = 2⁻⁵², the machine epsilon of double precision), where it "
            "was 1e-7 m, less than one unit in the last place of heads from 2²⁹ m (about "
            "5.4e8 m): an inner solve whose iterates reached such heads could stall at that "
            "floor until its iteration limit and be treated as failed (27 main solves and 57 "
            "system-curve solves of the corpus did). The methods summary states the test. A "
            "solve changes only where an iterate passes the new test and failed the old one; in "
            "the corpus of 5,136 projects (system curves included) that happens in 75 projects, "
            "at iterates whose largest head or loss was at least 1.6e7 m, and every other "
            "project is identical but for the methods summary and the flags and reports above. "
            "In those 75, the main solves of 55 take fewer Newton iterations (116,092 in the "
            "corpus, from 118,333; none takes more); 9 end in another valid state, the elements "
            "that change carrying exactly 0 m³/s on each side (fuzz_1446, fuzz_2522, fuzz_586, "
            "fuzzaf_20131, fuzzfc_10302, fuzzfc_10535, fuzzfc_10660, fuzzfc_10775 and "
            "fuzzfc_10931; both states pass the differential test's independent self-check); "
            "the reference case round_off_large_heads, whose heads near 4e9 m no float64 state "
            "brings within 1e-7 m, converges in 5 iterations, to its closed form, where it did "
            "not converge in 100 (the only change in convergence); 3 system-curve points gain a "
            "head (fuzz_2530 and fuzz_686) and none loses one; and every flow and head present "
            "in both is within 4.0e-13 of the project's largest flow and 3.7e-12 m, and every "
            "system-curve head within 3.4e-9 relative, but one of 3.6e-15 m at zero flow that is "
            "now 0 (corpus comparison).",
        ],
    },
    {
        "version": "1.3.0",
        "date": "2026-10-26",
        "changes": [
            "Adds the equipment element: a loss between two ports from a datasheet pressure drop "
            "at a rated flow and the density of the fluid it is rated for, or from a Cv or Kv (a "
            "rated point on water, converted as for valves), at constant K (scaled with the "
            "square of the flow and with density). Flows, heads, pressures, statuses, traces, "
            "messages and system curves of projects without equipment are unchanged (corpus "
            "comparison).",
        ],
    },
    {
        "version": "1.4.0",
        "date": "2026-10-28",
        "changes": [
            "Adds the orifice plate: ISO 5167-2's permanent pressure loss from the bore and the "
            "Reader-Harris/Gallagher discharge coefficient at D and D/2 tappings for every plate "
            "(held below ISO's lowest Reynolds number, flagged), or an entered coefficient at the "
            "plate's taps moved to D and D/2 tappings by ISO's ratio of the two tap sets' "
            "coefficients, with the differential pressure at a meter's taps and a flashing check "
            "at the vena contracta; a plate whose coefficient at D and D/2 tappings could exceed "
            "1 is refused. Flows, heads, pressures, statuses, traces, messages and system curves "
            "of projects without orifices are unchanged (corpus comparison).",
        ],
    },
    {
        "version": "1.5.0",
        "date": "2026-10-28",
        "changes": [
            "Adds the project library: pipe specs (a material, an inner diameter and an optional "
            "roughness) and loss coefficients (a K at the bore it is stated at, a Cv or a Kv), "
            "each with its source, defined once and referred to by pipe segments, valves and "
            "inline fittings. An element that refers to an entry is solved with exactly the "
            "values it would have with them entered on it: a spec's material, inner diameter and "
            "roughness (a library material without one takes its cited roughness at that inner "
            "diameter), a Cv or Kv converted as one entered there, and a K moved to the element's "
            "bore by K = K₀ (D/d₀)⁴, the same head loss at a given flow. A fitting on a Cv or Kv "
            "entry in laminar flow is flagged, as a valve's Cv or Kv is. Traces name each entry "
            "and its source, and the methods summary lists the library. Flows, heads, pressures, "
            "statuses, traces, messages and system curves of projects without a project library "
            "are unchanged (corpus comparison).",
        ],
    },
    {
        "version": "1.6.0",
        "date": "2026-10-29",
        "changes": [
            "Adds the liquid pressure relief valve: a conventional spring-loaded valve closed "
            "below its set pressure difference, its lift rising linearly with the overpressure (a "
            "convention, flagged; not the typical characteristic's surge and blowdown) to full "
            "lift at set plus overpressure (ASME's 10 % or 3 psi by default, for sets of at least "
            "15 psi), with API 520's liquid equation Q = Kd·A·√(2Δp/ρ) at its lift on the "
            "total-pressure difference between its ports; API 526 letters and effective areas at "
            "API 520's preliminary coefficient 0.65, or a certified area and rated coefficient. "
            "Flows, heads, pressures, statuses, traces, messages and system curves of projects "
            "without relief valves are unchanged (corpus comparison).",
        ],
    },
    {
        "version": "1.6.1",
        "date": "2026-11-03",
        "changes": [
            "A valve, an equipment item, a fitting entry, a connection's fittings or an orifice "
            "plate whose loss coefficient (c of h = cQ|Q|; for a plate, its K at the upper bound "
            "of its discharge coefficient over every flow, so that its K is at least that at "
            "every flow up to rounding) is above half the largest floating-point number, "
            "8.988465674311579·10³⁰⁷, is refused as a topology issue: the slope of its head loss, "
            "2c|Q|, is not a finite number at any flow but zero (for a plate whose K rounding "
            "leaves just below the bound, the slope's term in the change of K with its "
            "discharge coefficient is not), so a solve that evaluates it could only fail. A plate "
            "whose K is past the bound only at the discharge coefficients its law takes, which "
            "need not reach that upper bound, is not refused: a solve that stops on it names it "
            "(below). The refusal holds wherever the element is, as it already did for a "
            "coefficient that is not a finite number, so a project holding one whose slope the "
            "solve never evaluates (for example a valve isolated, locked closed or failed closed, "
            "a PRV or PSV its status rules keep from opening, or an element in a section that "
            "closed valves close off), which solved before, is now refused.",
            "A solve that stops on a value that is not a finite number names in its message each "
            "element whose law gave one, with the flow and its loss coefficient. Inputs at the "
            "schema's bounds that ended in an internal error are now refused (a pipe or an "
            "orifice plate whose size and fluid make its Reynolds number unrepresentable), "
            "reported as not converged (a law that cannot be computed at an iterate) or, in a "
            "converged solve, left out of the trace (a velocity whose square overflows). The "
            "orifice plate's refusal also holds wherever the plate is: a plate on which ISO "
            "5167-2's discharge coefficient is evaluated, in a fluid that makes its Reynolds "
            "number per unit flow, 4ρ/(πDμ), not a finite number, which solved before where the "
            "solve never evaluated the plate, is now refused. So is a plate on ISO 5167-2's "
            "discharge coefficient at corner or flange taps whose meter coefficient fluids cannot "
            "evaluate at those taps' own lowest Reynolds number (at flange tappings 170000 β² D, "
            "which can be far above the loss's): it ended in an internal error wherever the "
            "results gave its reading, and solved before where they did not (a plate closed off), "
            "as a system curve through it did. A relief valve whose trace's slope at zero flow "
            "divided by a product that underflows to zero (a tiny set in a very light liquid) is "
            "solved, with that slope in its trace. Apart from these, flows, heads, pressures, "
            "statuses, traces, messages and system curves are unchanged (corpus comparison).",
        ],
    },
    {
        "version": "1.6.2",
        "date": "2026-11-26",
        "changes": [
            "A pump group's system duty check agrees where the group system curve is vertical at "
            "the duty's flow: where its point there has no rise because a control valve sits at "
            "its switch (valve_at_switch, with the rise with the valve fully open and the side of "
            "it that holds), every rise on that side holds at that flow, and the check agrees "
            "when the duty's rise lies on that side, within 0.5 % of the rise or 0.01 m, "
            "whichever is looser. Its head stays null, and its message says that the curve "
            "passes through the duty on its vertical part, or, for a rise on the other side, "
            "that it does not. Where both duty checks agree, the Group point is the two curves' "
            "crossing, as at the flow control valves' setpoints of the condenser water example. "
            "Apart from a point at a flow where a flow control valve is held open above its "
            "setpoint (the next item), every flow, rise and point of every group curve and group "
            "system curve is unchanged.",
            "A system curve also gives its limit points: one at its flow limit, above which no "
            "steady state carries the forced flow, and one at its floor, below which none does, "
            "where either is positive and finite, lies inside the curve's range, above its least "
            "flow, and inside the window between the floor and the limit, and is at none of its "
            "evenly spaced flows (a floor equal to the limit is one point), each solved alone "
            "after them from the network's initial state. "
            "There a flow control valve across the cut often sits at its switch, where the curve "
            "is vertical from the rise with the valve fully open; where the cut is not the "
            "least, no steady state carries that flow either, and the point has no head and says "
            "why. A flow control valve held open while it passes more than its setpoint is no "
            "longer read as another valve's switch, so a point at such a flow, on the evenly "
            "spaced flows (a group system curve's too) or at a limit, has no head and says why; "
            "on 1.6.1 an evenly spaced flow exactly at such a limit could show a false vertical. "
            "Apart from that, every point at the evenly spaced flows is unchanged, bit for bit; "
            "the group system curve gets no limit points.",
            "An orifice plate's coefficient test (ORIFICE_OUT_OF_RANGE: K/(2gA²) a finite "
            "positive number at every flow) is taken again, where its closed-form bound refuses "
            "the plate, at the least discharge coefficient the plate's law takes at any flow: "
            "the entered value where it is used as entered; for a value entered at corner or "
            "flange taps, that value times the least ratio of the two tap sets' ISO 5167-2 "
            "coefficients over every Reynolds number from the lowest; for ISO 5167-2's own "
            "coefficient, its value at D and D/2 tappings at infinite Reynolds number. A "
            "coefficient entered at corner or flange taps in a band just above where the refusal "
            "began (coefficients of about 10⁻¹⁵⁵ to 10⁻¹⁴⁷ on pipes of 1 mm to 1 m) was "
            "refused and is now accepted, or refused by the slope test instead; no plate is "
            "newly refused. A plate still refused quotes the least coefficient its law takes.",
            "A reservoir or reference node whose fixed head, its surface or port elevation plus "
            "its gauge pressure over ρg, is not a finite number (a density near the least the "
            "schema allows) is refused as a topology issue (BOUNDARY_HEAD_OUT_OF_RANGE), "
            "wherever it is: every solve of such a project diverged at its first iteration, "
            "naming nothing. A goal seek whose bound on such a pressure gives such a head is "
            "refused. An iteration that diverges where every law gives a finite value now names "
            "each element whose energy balance is not a finite number, with the EGLs at its ends "
            "and the component that fixes the head there (nonFiniteBalanceAt).",
            "Where a Newton step's matrix is singular in floating point, the message and the "
            "not-converged flag name each link whose weight 1/(dh/dQ) is lost in rounding where "
            "it alone joins free nodes to every fixed head (for example a valve with a loss "
            "coefficient above about 3·10¹⁹ s²/m⁵ before an assigned flow or a dead end), with "
            "its slope, flow and loss coefficient, and say which iteration's flows they are. The "
            "step is unchanged, so such a solve still does not converge. Apart from these, "
            "flows, heads, pressures, statuses, traces, messages and system curves are "
            "unchanged (corpus comparison).",
        ],
    },
    {
        "version": "1.6.3",
        "date": "2026-11-28",
        "changes": [
            "A system curve's point at its flow limit, where every element across the cut that "
            "sets the limit passes nothing that way (check valves, and flow control, pressure "
            "reducing, pressure sustaining or relief valves or pumps against the flow, so that "
            "the assigned flows alone set the limit) and passes no flow, open at zero flow or a "
            "pressure reducing or sustaining valve active at its setting, now has no head where "
            "closing those of them that are open or at their settings leaves no reservoir or "
            "reference node fixing the pressure between them and the pump, and nothing that "
            "pressure moves (up on the discharge's side, down on the suction's) changes its "
            "status. Closed, they hold any higher head, so every head across the pump at or above "
            "the one solved holds at that flow, and the curve is vertical from it "
            "(valve_at_switch, with that head as openHead, openHeadBound 'lower', the elements as "
            "componentIds and no NPSHa; the message says 'at this flow, the flow limit, ' and "
            "that they pass no flow, open at zero flow or at their settings). This holds at the "
            "limit point and at an evenly spaced flow at the limit (to within the status rules' "
            "and the solver's tolerances), a group's duty point at the limit included, on a "
            "pump's system curve and on a pump group's system curve, whose system duty check "
            "then agrees with a duty at that flow, on that vertical (one that still disagrees "
            "says the duty is off the vertical part). On 1.6.2 such a point gave the head "
            "solved, the lowest of those that hold, as its only head: a pump feeding an assigned "
            "flow beside "
            "a standby supply that a check valve keeps shut had its operating point 39.8 m above "
            "the end of its system curve. Where something else fixes that pressure, where "
            "something it moves would change its status (a PRV passing an assigned supply into "
            "the discharge's side turns active at its setting, so that only a segment of heads "
            "holds), where heads below the one solved may hold too (a part of the pump's side "
            "that elements passing no flow, closed, would leave free to move the way that lowers "
            "the head, as where the limit's floor is the same flow; or a pump group's duty at "
            "that flow below it), or where the cut holds a "
            "flow control valve passing its setpoint, the point is as before. The methods "
            "summary says so.",
            "A pump group's system curve also gives its limit points (limitPoints, in "
            "/system-curve's point form), as each pump's system curve has since 1.6.2: one at "
            "the station's flow limit and one at its floor, each where it lies inside the "
            "curve's range and the window between them and is neither one of its evenly spaced "
            "flows nor the duty's flow, solved alone after them from the network's initial "
            "state. This supersedes 1.6.2's 'the group system curve gets no limit points'.",
            "Apart from these points and the words and flag details below, every point of every "
            "system curve and pump group system curve, and every flow, head, pressure, status "
            "and flag of a solve, is unchanged, bit for bit: the curves by the corpus's "
            "/system-curve and pump group system curve comparisons; a pump's system curve in a "
            "solve, which lists only its points with a head, by a unit test (it leaves out an "
            "evenly spaced flow exactly at such a limit, and its trace note counts that flow "
            "among those without a head; no corpus case has one); and the solve's values "
            "(corpus comparison).",
            "PUMP_FLOW_REVERSAL's details say which side of a pump held at no flow is closed "
            "off (closedOff: 'suction' or 'discharge' where it runs dead-headed at its shutoff "
            "head, 'both' where both are; absent where the system head across it exceeds its "
            "shutoff head with both its sides' heads known), as PUMP_SETPOINT_NOT_MET's already "
            "did; the web app names that side, where before it named the discharge whatever "
            "side was closed. Messages are unchanged.",
            "A pump held at no flow where the system head across it exceeds its shutoff head but "
            "not its curve's highest point at its speed (a curve that rises from zero flow) is "
            "no longer said to have its flow reverse: PUMP_FLOW_REVERSAL's message and the "
            "pump's trace note say that a running point may exist where the curve is above its "
            "shutoff head, which the status rule (EPANET 2.2's, against the shutoff head) does "
            "not look for, and the flag's details add that point (peakHead, s² × the highest "
            "point's head, and peakFlow, s × its flow). The end tangent beyond the curve's last "
            "point is not taken. Words and details only: the status and every value are as "
            "before.",
            "A solve that did not converge because an inner solve stopped at Maximum iterations "
            "while still converging steadily now says so; before, it said that the status and "
            "branch-loss updates keep returning to this state, as for a cycle of statuses. "
            "Still converging steadily: its largest flow change fell in each of its last 10 "
            "iterations, towards zero rather than towards a floor, with little left to fall, "
            "and was still above its stop tolerance, or, where it was within it, its largest "
            "energy residual, still above its tolerance, fell in each of those iterations too, "
            "towards zero and at a steady rate. The words give those declines, an estimate of "
            "the further iterations that would bring the flow change and the energy residual "
            "within their tolerances where each falls at a steady rate, and that raising "
            "Maximum iterations may let it converge, or that Maximum iterations is already the "
            "largest allowed. A system curve's point that did not converge for this reason "
            "carries the same words. Where the message also says that no steady state exists, "
            "or that flow controls are over-controlled, it is as before. Words only: every "
            "iteration and value is as before (corpus comparison at the projects' own "
            "settings, at Maximum iterations 25 and at Tolerance 1e-5).",
        ],
    },
    {
        "version": "1.6.4",
        "date": "2026-11-30",
        "changes": [
            "A pump group whose station holds a bypass (a way between its inlet and outlet that "
            "passes no pump, such as a minimum-flow relief line between the headers) keeps its "
            "inlet on the pumps' suction side whatever the case's flow. Each pump's direction is "
            "read along the piping that joins the two sides: every route between them through it "
            "passes its separating points in one order, and a pump faces from the inlet to the "
            "outlet when the way through it leaves that piping before it returns to it in that "
            "order. Where the case's flow runs back through the bypass, the duty's flow is now "
            "negative and its rise positive, and the group curve and the group system curve are "
            "read in the pumps' frame; on 1.6.3 the inlet and outlet were swapped there, the "
            "flow positive, the rise negative and the group curve back to front. At a duty "
            "without flow (within the solver's continuity tolerance) the inlet is the pumps' "
            "suction side, not the port first in the network.",
            "Such a station whose pumps face opposite ways along that piping is refused "
            "(MEMBERS_OPPOSED, MEMBER_REVERSED), as one without a bypass is, its message saying "
            "that the pumps were read along the piping that joins their sides; on 1.6.3 it was "
            "accepted as mixed. A station read so stays mixed, and its default range still adds "
            "every pump's shutoff head.",
            "Where that piping runs round a pump by more than one route (a second bypass, or a "
            "looped header between them), so that a way through a pump leaves and returns "
            "between the same two separating points, or where no pump faces one way only, the "
            "pumps' directions are not read: the inlet is, as before, the port the duty's flow "
            "enters, and a pump piped backwards there is not refused (a known limit). The "
            "methods' station item says which reading was made.",
            "/solve and every pump's /system-curve are unchanged (corpus comparison), and so is "
            "every other pump group's /pump-group-curve answer, both curves, apart from the "
            "method version (every corpus group and every pump alone, against 1.6.3).",
        ],
    },
    {
        "version": "1.6.5",
        "date": "2026-12-02",
        "changes": [
            "A pump, pressure reducing or flow control valve, check valve or relief valve that "
            "closed beyond a Crane tee's leg held at zero flow (a leg whose flow kept reversing) "
            "now opens where its rule opens it: the closed elements around the section between the "
            "leg and it, which has no head of its own, are re-tested against the heads that "
            "section can take with the leg's port between its two flow patterns' zero-flow limits, "
            "on the level of the tee's flowing ports, and the leg is then released by its own "
            "test. On 1.6.4 the leg's release test read the section's missing head as a dead end "
            "and the section's re-test left the leg out, so the solve converged with the element "
            "left closed, reported closed off with that section (ISOLATED_SECTION) or closed (a "
            "pump at no flow, said to run dead-headed against the closed-off side), whatever the "
            "leg's band said. This reached ordinary networks: a pump feeding a Crane tee whose "
            "branch leads through a PRV to a tank and whose run leads through an FCV set at "
            "0.01 m³/s to another tank ran at 0.01 m³/s with the PRV closed off, and now runs at "
            "0.0328 m³/s with the PRV open. A held leg whose port lies in a section that no fixed "
            "head reaches and whose assigned flows do not sum to zero is released toward the level "
            "that section would run to (down with a net demand, up with a net supply), as the "
            "closed elements around such a section already were; on 1.6.4 such a solve ended not "
            "converged, saying that no steady state carries the assigned flows, where one exists. "
            "A few networks whose 1.6.4 answer converged with such an element closed against its "
            "rule now end not converged (none in the corpus or the fuzz networks): one stops at "
            "the limit on outer iterations although a steady state exists, its statuses reached "
            "only at the limit (a known limit); one with two flow control valves in series at "
            "equal setpoints, which leave the pressure between them undetermined, says that "
            "statuses or branch losses are still changing after its outer iterations rather than "
            "naming the equal setpoints (a known limit); and one where a flow control valve and an "
            "assigned flow fix the same flow is now reported as over-controlled, its pressure "
            "undetermined, which is right (1.6.4 had the valve closed off with a forward head "
            "across it that its rule opens).",
            "A fixed-speed pump on a curve that rises above its shutoff head, whose status rule "
            "has no state it can keep (open, its head is above s²H₀(0) + Htol, where EPANET 2.2's "
            "pumpstatus closes it; closed, the head across it at zero flow is at most s²H₀(0), "
            "where the rule re-opens it), now runs at the operating point the solve reaches: its "
            "head test is left out while its head stays within its curve's highest point at its "
            "speed, s²H₀,max + Htol, and its reverse-flow test is kept. On 1.6.4 such a solve "
            "ended not converged, saying that statuses oscillate between states already solved; a "
            "pump on the curve 30, 31, 28 and 20 m at 0, 0.01, 0.02 and 0.03 m³/s against a static "
            "head of 29.5 m, which ended so, now runs at 0.01388 m³/s and 30.40 m. This holds too "
            "where the cycle passes through a Crane tee's loss updates, and where two pumps in "
            "parallel are held at once (each starts from the flow it last ran at, and a pump held "
            "stays held where the loop goes back to an earlier state). At convergence each pump so "
            "held that runs above s²H₀(0) + Htol is solved closed, every other element in its "
            "final status and the tees' losses updated for that state until they settle; where no "
            "status rule changes any status there, that closed state holds, and the pump is closed "
            "and not held again in that solve; where the losses do not settle within the limit on "
            "outer iterations, it is not shown to hold and the pump stays held. A speed-controlled "
            "pump is never held, and a pump whose rule closed it with its head above its curve's "
            "highest point is not held either, so such a solve still ends not converged (statuses "
            "oscillate). Wherever EPANET's rule has a state it can keep, it is kept as before: a "
            "pump whose head across it at zero flow is above its shutoff head is still reported at "
            "no flow, even where a running point exists below its curve's highest point. The trace "
            "of a held pump states the inequalities that hold, with their numbers (EGL_d − EGL_s > "
            "s²H₀(0) + Htol; the head across it closed at most s²H₀(0), or why that closed state "
            "does not hold; EGL_d − EGL_s ≤ s²H₀,max + Htol at s·Q₀,peak; a forward flow), and the "
            "methods summary adds an item to its Pumps section, with a reference to the design "
            "decision it follows, only where a pump is held; no flag is added. Where such a curve "
            "meets the system at more than one point below its highest point, the solve reports "
            "the one its iterations reach, at the lower flow on some networks and at the higher on "
            "others; nothing in the method chooses between them, and a pump started from rest "
            "reaches the lowest (a known limit).",
            "A pump group's curve, at every point and at the duty, now reads each pump's flow and "
            "the station's flow from the solve's flows as /solve reports them: a flow within the "
            "solver's round-off (at most 10⁻¹² × the largest flow plus 10⁻¹⁴ m³/s), or in a "
            "dead-end branch, is exactly 0. At a point, the station's flow is also 0 where it lies "
            "within the solver's continuity tolerance summed over the station's nodes, the "
            "resolution to which the solve determines the net flow from its inlet (several pumps' "
            "round-off can add up in one header past one link's floor), and there each of the "
            "station's links whose flow lies within that same tolerance reads 0 too, so a pump at "
            "its shutoff head reads 0 beside the station's 0; a flow circulating inside the "
            "station, through a bypass, lies far above it and stays. A pump that runs behind a "
            "closed valve reads 0 at every rise and is beyond its curve's data only where its "
            "reported flow is; on 1.6.4 they carried the solver's round-off (a station flow of "
            "8.745·10⁻¹⁶ m³/s at a rise of 45 m, a pump's −1.8·10⁻²¹ m³/s in the duty check), "
            "whose sign could put a point beyond the data. Every duty's flow is read from the "
            "reported flows too, so a duty whose flows at the station's inlet read 0 as reported, "
            "where 1.6.4 summed their round-off (every pump off, pumps reported at 0 at their "
            "shutoff heads or closed by their rules, or a pump whose flow circulates inside the "
            "station with none from its inlet), now has a flow of exactly 0, the lower end of the "
            "default flow range, and the group system curve marks the duty at that evenly spaced "
            "flow (a pump at its shutoff head reported above the floor keeps its flow, and so does "
            "the duty, as on 1.6.4): where 1.6.4's round-off flow was above zero it added a point "
            "beside Q = 0, which goes (5 at 5 evenly spaced flows with every pump off, where 1.6.4 "
            "had 6); where it was below zero it was already the grid's first flow, which now "
            "starts at 0. The duty check is then made at zero flow, in the words its point at zero "
            "flow already gave (a side of the station closed off, or the rise undetermined at zero "
            "flow), with no head where that point has none, where 1.6.4's, at the round-off flow, "
            "said that the forced flow passes nowhere or that no steady state carries it; no "
            "verdict changes (corpus comparison).",
            "Every other result is unchanged: where none of these applies, every flow, head, "
            "pressure, status, flag, message, trace and methods text of a solve, every point of "
            "every system curve and every value of every pump group's curves are as before (corpus "
            "comparison).",
        ],
    },
    {
        "version": "1.6.6",
        "date": "2026-12-14",
        "changes": [
            "A fixed-speed pump on a curve that rises at zero flow, whose status rule closed it on "
            "reverse flow alone in a cycle and whose open state was then solved again from zero "
            "flow, and which that solve left open at zero flow, is solved once more from its "
            "curve's highest point's flow (at its speed); on 1.6.5 it was reported at zero flow. "
            "Where the static head equals the shutoff head, as round inputs make it (a 30 m lift "
            "against a 30 m shutoff head), zero flow also balances such a pump, but its head rises "
            "from there faster than the system's, so zero flow is no state it keeps; from zero "
            "flow, Newton's step was decided by the last bits of the linear solve, which differ "
            "between processors' math libraries, and on 1.6.5 the same project reported the pump "
            "running at 0.0 m³/s on one (OpenBLAS's AVX2 kernels) and at its running point on "
            "another. A pump on the curve 30, 31, 29, 31 and 20 m at 0 to 0.04 m³/s against a "
            "static head of exactly 30 m now runs at 0.01235 m³/s with either. Where the solve "
            "from that start does not converge, it is run again as on 1.6.5 and that answer "
            "stands, its message counting the Newton iterations of both solves. Where the curve "
            "meets the system at more than one running point, the solve from that start can reach "
            "a farther one than a solve from zero flow does (a known limit), and where it does not "
            "converge, 1.6.5's answer can still differ between processors. Every result satisfies "
            "the same laws and rules.",
            "Every other result is unchanged: where no such pump is left at zero flow, every flow, "
            "head, pressure, status, flag, message, trace and methods text of a solve, every point "
            "of every system curve and every value of every pump group's curves are as before "
            "(corpus comparison), and no solve that converged on 1.6.5 fails to converge (3,747 "
            "networks with such pumps, solved with both kernels).",
        ],
    },
    {
        "version": "1.6.7",
        "date": "2026-12-15",
        "changes": [
            "A solve that did not converge because an inner solve stopped at Maximum iterations "
            "is now said to be still converging also where its largest flow change fell in each "
            "of its last 10 iterations slowly and steadily but far from where it converges (each "
            "change at least 0.75 of the one before, the smallest of those ratios at least the "
            "square of the largest), as a value taken from the previous iterate falls (an active "
            "PRV's velocity head); on 1.6.6 the words said that the status and branch-loss updates "
            "keep returning to this state. Two PRVs in series on 0.3 m spools at the default 100 "
            "iterations, which converge in 340 iterations, are such a solve. Its estimate of "
            "further iterations can be short (up to 1.37 times, measured); the words say only "
            "what the declines would need at those rates and that more iterations may let it "
            "converge.",
            "Where another link's energy residual is farther outside its own tolerance than the "
            "largest residual is outside its link's (the tolerances grow with a link's heads and "
            "its loss), the words give no estimate of further iterations: one from the largest "
            "residual's decline follows the wrong link and can be short (215 where 300 were "
            "needed). Where the flow change is already within its stop tolerance, such a solve "
            "is no longer said to be still converging (its words are those before 1.6.3, as where "
            "the largest residual is within its own tolerance while another link's is not).",
            "With no control active, in a network with elements whose statuses their rules decide "
            "(pumps, check valves, relief or control valves whose status the user did not fix), "
            "the words now say that the solve in the statuses reached was still converging, and "
            "that raising Maximum iterations may let it converge, after which the status rules may "
            "change those statuses: on four assigned-flow test networks that solve converged with "
            "a few more iterations, while the project converged at no higher limit up to 1,000 "
            "(three ended with no steady state at every limit above those they stopped at; the "
            "fourth, stopped at 12, ended at its iteration limit at 13 to 17, its words not saying "
            "that it was still converging, and with no steady state from 18). In a network with "
            "crane-model tees or wyes, whose losses the outer loop updates once a solve converges, "
            "the words now say that the solve in the branch losses reached was still converging, "
            "after which the branch-loss updates may change those losses (a crane wye whose first "
            "solve stops at 11 iterations ends with an unsupported flow pattern at every higher "
            "limit), and in a network with both, that the solve in the statuses and branch losses "
            "reached was still converging, after which the status and branch-loss updates may "
            "change them. A network with neither keeps the words of 1.6.6.",
            "A decline's first and last values now print at one number of significant digits, so "
            "that a fall of less than one three-digit step reads as a fall ('from 1.2349e-05 m³/s "
            "to 1.23478e-05 m³/s', where 1.6.6 printed 'from 1.23e-05 m³/s', a rise); and a last "
            "value whose shortest print is four figures ending in a 5, the value itself on one "
            "side of that tie, prints more figures of its exact value where its three-digit print "
            "is the same as its window's first value's, or as the tolerance's that the words say "
            "it would reach (each of its prints of 4 to 15 digits is that tie, which is passed "
            "over): 1.01499999999999997e-14, not 1.015e-14, which rounds up to 1.02e-14 beside the "
            "1.01e-14 printed before it. Elsewhere it prints at three digits, as before.",
            "PUMP_FLOW_REVERSAL's message for a pump held at no flow with a side closed off now "
            "reads 'its discharge (or suction) is closed off, so it runs dead-headed at its "
            "shutoff head (… m at speed …) and is held at no flow', no longer adding that flow "
            "would reverse and that the pump's check holds it at zero, and with both sides closed "
            "off 'both its sides are closed off, so it is held at no flow (its shutoff head: …)', "
            "no longer that the system head exceeds its shutoff head: both were false behind a "
            "PRV that its rule closed, where flow would go forward with it open. Every such flag's "
            "message changes (358 flags with a side closed off in 326 corpus projects on 1.6.6: "
            "182 discharge, 105 suction, 71 both). The flag's code, severity and details are "
            "unchanged.",
            "A fixed-speed pump on a curve that rises at zero flow, whose status rule closed it on "
            "reverse flow alone in a cycle, now has its open state solved again from the first "
            "crossing of its own head balance found at the scanned flows (the curve's points and "
            "four equal parts of each rising piece), the head across it found with solves at fixed "
            "flows as for its system curve and the crossing refined by Brent's method, where it is "
            "the only pump retried in that step and none is held in it; so does the only such pump "
            "with which the solve would end open at zero flow, and, where there is none, the only "
            "such pump with which it would end closed with the head across it within round-off of "
            "its shutoff head (within max(8 ulp of that head, 1e-9 m)), where the last bits of the "
            "linear solve kept it closed, which is re-opened. On 1.6.6 the retry started from zero "
            "flow, and then from its curve's highest point's flow, and Newton's long step on the "
            "rising curve chose the root: at a static head equal to the shutoff head the last bits "
            "of the linear solve decided it, and the same project reported a later running point, "
            "zero flow or that the statuses oscillate depending on the processor's math library "
            "(OpenBLAS's AVX2 kernels or the default ones). The curve 30, 31, 29, 31 and 20 m at 0 "
            "to 0.04 m³/s on 2 m and 2 m pipes at a static head of exactly 30 m, which ran at "
            "0.03168 m³/s with the one and did not converge with the other, now runs at 0.01456 "
            "m³/s with either, and D9's hump line at 31.95 m, which ran at 0.03306 m³/s, now runs "
            "at 0.01589 m³/s, its first stable root. The curve 30, 32.43, 29.99, 30.71 and 13.88 m "
            "at 0 to 0.04 m³/s at speed 0.8 on 2 m and 2 m pipes at a static head of exactly 19.2 "
            "m, which ran at 0.02463 m³/s with the AVX2 kernels and stayed closed at no flow with "
            "the default ones, now runs at 0.01454 m³/s with either, while a pump closed 1e-6 m "
            "above its shutoff head stays closed at no flow, as on 1.6.6 (CS-2). A stable crossing "
            "and the next, unstable, one inside one scanned part are not seen, and a later "
            "crossing is used (a known limit). Where the solve from the crossing does not "
            "converge, it is run again as on 1.6.6 and that answer stands, so no solve that "
            "converged on 1.6.6 fails to converge, though the search and that second run take "
            "time, and a solve near the request's time budget can now run out of it; iteration "
            "counts include every run and every solve at a fixed flow. Speed-controlled pumps "
            "are never searched.",
            "A nearly closed valve, or another link whose loss coefficient is very large, before a "
            "dead end or an assigned flow: its weight 1/(dh/dQ) in the Newton step is lost in "
            "rounding beside far larger ones and the step's matrix is singular, and on 1.6.6 the "
            "solve ended not converged ('the linear system could not be solved (singular "
            "matrix)', naming the valve where its weight was found lost), though the steady "
            "state is determined. Where the solve ends not converged and an inner solve met a "
            "singular step on which a bridge step is available (such a step, or any other "
            "singular step on which one is: the 6 fuzz solves that run again met theirs in "
            "runaway iterates, at flows of 1e6 m³/s and more), it is now run again taking bridge "
            "steps: every link that alone joins a part of the network with no fixed or held head "
            "to the rest (a bridge, Tarjan's algorithm) is cut, the part's flow follows from its "
            "own continuity and its head from the bridge's own law at that flow, solved exactly, "
            "and the rest is solved as usual. Its answer stands where it converges: such a valve "
            "before a plug carries no flow, the reservoir's head beyond it, and before an "
            "assigned flow it carries that flow, the head beyond it set by its own law (Cv 1e-6 "
            "on 0.1 m before 0.01 m³/s out: an EGL of about -1.77e16 m, flagged below the vapour "
            "pressure). Of 903 such test networks, 168 did not converge on 1.6.6 and all now "
            "converge to their closed forms (no flow and every EGL exactly the reservoir's 10 m "
            "before a plug; before an assigned flow, its flow exactly and its heads within "
            "1.84e-16 relative of the closed form), with either OpenBLAS kernel, and none of the "
            "735 that converged changed. Where it does not converge, the first run ended on such "
            "a step and the run again ends for a reason of the network's own, not on an inner "
            "solve that failed (no reservoir reaching an assigned flow, over-control, statuses "
            "that oscillate), that reason's message stands: a check valve facing the wrong way or "
            "an active PSV beyond the valve now reads 'no reservoir or reference node reaches …', "
            "where 1.6.6 named the valve, and an FCV beyond it, whose 1.6.6 message gave its own "
            "reason and then the singular step, now gives its own reason alone. That reason is "
            "the status rules' own, as reliable as 1.6.6's loop, which can end on a false 'no "
            "steady state' where a control was closed by its failed-solve fallback (two PRVs in "
            "series before nearly closed valves). Neither the run again's answer nor its reason "
            "stands where a status rule on its way was decided within the round-off of the EGLs "
            "at its element's ends (4ε times the larger of them, metres to hundreds of metres "
            "beyond such a valve, where a check valve's or a pump's head difference is lost), nor "
            "a converged answer whose pressures are not finite numbers (c = 1e306 s²/m⁵ before 1 "
            "m³/s out: an EGL of -1e306 m, whose pressure overflows); there the first run's "
            "message stands: a check valve cracking at 1e3 Pa on one path of a loop beyond Cv "
            "1e-6, whose closed form carries 0.0322 m³/s through it, would otherwise have stood "
            "converged closed with the other path carrying the whole 0.05 m³/s, and in series "
            "before an assigned flow on 'no reservoir … reaches …', though it opens; a check "
            "valve or a pump in series "
            "beyond such a valve before an assigned flow keeps the first run's message so, and "
            "otherwise the first run's message stands, word for word. Iteration counts include "
            "both runs, except where the request's time budget runs out during the run again, "
            "where the first run's answer keeps its own counts. Still not converging, as on "
            "1.6.6: two nearly closed valves in parallel into one dead part (no single link cuts "
            "it off), a plugged branch beyond such a valve whose own iterate runs away (c = 1e240 "
            "and 1e274 s²/m⁵), and some nearly closed valves beyond a nearly closed valve that "
            "carries an assigned flow (bridges within bridges), some of which converge with one "
            "OpenBLAS kernel and not with the other. The run again takes time from the request's "
            "budget, and where the budget runs out during it, the first run's answer stands: it "
            "took about 0.3 s in the fuzz profiles, where 6 failing solves run again, fail again "
            "and keep their message (95 to 140 more Newton iterations), and at most about 3.6 s "
            "on constructed networks of up to 999 components with up to 350 PRVs (measured on a "
            "shared 4-CPU host, three runs on each OpenBLAS kernel: 2.5 to 3.6 s where the run "
            "again ends at its iteration limit of 1000, 0.05 to 0.27 s where it converges), so a "
            "solve near the request's time budget can now run out of it; and a request that "
            "solves many times "
            "runs again at every failing solve, so later work of the same request (a system "
            "curve's further points, a goal seek's further trials, a pump group's further "
            "curves) can reach it sooner (a comb of 100 nearly closed gates behind one, 306 "
            "components, at Maximum iterations 1000: its /system-curve took 0.38 s on 1.6.6 and "
            "the whole 45 s here, 25 or 26 of its 41 points not computed). "
            "System-curve points, pump-group curves, goal-seek trials and scenario cases whose "
            "solves end so change likewise.",
            "Where a Newton step's matrix is singular and no weight lost in rounding is found "
            "that leaves a part of the network with no fixed or held head, the message, which on "
            "1.6.6 read 'the linear system could not be solved (singular matrix)' alone, now "
            "says which iterate it was and gives two facts that hold without a threshold: the "
            "link whose weight 1/(dh/dQ) is the smallest share of a sum in the matrix, in units "
            "in the last place of the sum of the other weights at its end, with its slope and "
            "flow, and the iterate's largest flow and its link (two nearly closed valves in "
            "parallel before a plug: '…; the smallest share of a sum is the weight of 'VB', "
            "0.248 units in the last place of the sum of the other weights at its end (a slope "
            "of 9.08e+15 s/m² at a flow of -0.000589 m³/s); the largest flow of that iterate is "
            "0.00104 m³/s, in 'L2''). The NOT_CONVERGED flag gives them as "
            "singularStepWeakestAt, singularStepWeakestShare, singularStepLargestFlowAt and "
            "singularStepLargestFlow, finite values only.",
            "An active check or stop-check valve whose cracking head Δp_c/(ρ g) is not a finite "
            "number (above the largest floating-point number: at the schema's largest cracking "
            "pressure, 1e7 Pa, in a density below about 5.67e-303 kg/m³) now starts closed and "
            "stays closed: no head across it can exceed its cracking head. On 1.6.6 it started "
            "open and the solve stopped at its first iterate, diverged ('not a finite number in "
            "the law of …'). Between reservoirs at 20 m and 1 m in 5e-305 kg/m³ it now converges "
            "closed at no flow, either way round, each side at its own reservoir's level, as at "
            "the finite side of that edge; its CHECK_VALVE_CLOSED flag says that its cracking "
            "head is above the largest floating-point number (1.79769e+308 m) and gives no "
            "crackingHead, and its trace says so where it gave the value, and the methods "
            "summary names it. Closed off between isolated gate valves, where it converged "
            "open, it is now closed, so its ISOLATED_SECTION flag splits in two, as for a valve "
            "locked closed.",
            "Where a solve ends not converged and an active PRV's or PSV's inner solve diverged "
            "on its held head z + p/(ρ g) + v²/(2g), or on an energy balance at it, the pressure "
            "head p/(ρ g) of its setpoint not a finite number or above half the largest "
            "floating-point number in magnitude, and the loop left the valve out of that state, "
            "the message now names it first, with the pressure head p/(ρ g) of its setpoint and "
            "that solve's message ('PRV 'V1' could not be solved active: the pressure head p/(ρ "
            "g) of its setpoint, p = -100000 Pa(g) at ρ = 5e-305 kg/m³, is above the largest "
            "floating-point number, 1.79769e+308 m, in magnitude, and the solve with it active "
            "diverged (…); the solve ends with it closed: '), before the final reason, which is "
            "unchanged; on 1.6.6 only the closed state's 'no reservoir … reaches …' was given. "
            "A held head that overflows only through its velocity head at a flow that ran away "
            "names nothing. Where such a valve's solve converges "
            "(between reservoirs, or at +1e5 Pa(g) before an assigned flow), its trace now "
            "states its status rule's bound in words ('H_set − Htol, which is below the most "
            "negative floating-point number (-1.79769e+308 m)'), where it printed a number that "
            "is not finite, and says why its setpoint head has no value.",
            "An orifice plate whose flow is reported as 0 while the solved head loss h across it "
            "lies beyond the energy stop test's tolerance (a round-off flow, below the zero "
            "report, at which a plate with a tiny discharge coefficient takes the head) now "
            "reads its differential pressure from that head loss, Δp = ρ g h (1 − β⁴)/((C_M "
            "β²)((C_M β²) K)), ISO 5167-2 eq. (1) with h = K v|v|/(2g) at one flow, and its "
            "trace's vena contracta drop likewise with C_L, with a note; on 1.6.6 the reading "
            "was null (a factor that overflows, times zero) or 0 Pa beside a permanent loss of "
            "the whole head. The plate D 0.2 m, bore 0.1 m, flange taps, C_e "
            "2.0773717524832402e-153, in 1000 kg/m³ at 10 Pa·s with 10 m across it now reads "
            "97,952.95 Pa where it read null, and the same line in water at C_e 1e-14 reads "
            "97,757.04 Pa where it read 0 Pa. A negative head loss there reads negative and is "
            "flagged CORRELATION_OUT_OF_RANGE for reverse flow, as a negative flow is. Within the "
            "tolerance the reading is that at the reported flow, 0 (null on 1.6.6 where the "
            "factor overflowed), and a plate on a dead-end link reads 0. Goal seek's trials on "
            "that reading change likewise. No flow, head or status changes, and every reading "
            "at a non-zero reported flow is as before.",
            "Apart from the items above that change values (the pumps searched from a first "
            "crossing, the solves that now converge with bridge steps, the check valves whose "
            "cracking head is not a finite number and the plates' readings at a reported flow of "
            "0), words only: where no search finds a crossing from which the solve converges and "
            "no run again with bridge steps stands, no flow, head, pressure, status, flag code or "
            "flag detail of a solve changes, but the NOT_CONVERGED details of a singular step "
            "that names no lost weight, nor any value, reason code or component list of a point "
            "of a system curve or a pump group's curves (whose solves at each flow search such a "
            "pump, and run again with bridge steps, as a solve does), whose messages change only "
            "as the items above say, and their iteration counts only by a search's solves and a "
            "run again with bridge steps (to be confirmed by the corpus comparison).",
        ],
    },
]
