# Solver limits (2026-12-15)

**Status: decided by the designers (2026-12-15) under the owner's request below; building on `claude/kind-wozniak-oui7h9`, one `METHOD_VERSION` 1.6.6 → 1.6.7 for the whole branch (§2). Slice D built (§10); its proofs pending.** Six slices, built and proven one at a time in the order of §2. Review record §9, as built §10. Follows [`loose-ends.md`](loose-ends.md) (§2 SC-1…SC-4, §3 A2, §7 SB-1…SB-5 and OP-1…OP-4, §10 C) and the 1.6.6 record (D9 *Zero flow at the shutoff head*).

## 1. Scope

**The request (2026-12-15).** "complete the Solver limits I can work on without a product decision". These are the four roadmap areas (`roadmap.md` §2) named in the answer before it:
- **A. A pump at its shutoff head (1.6.6).** With an exact tie the answer can still differ between processors (170 of 3,284 test networks). The fix the roadmap names is a search along the pump's own head balance, which reports the first running point.
- **B. System-curve limit points.** The true flow limit where flow control valves sit on parallel paths, and several layouts where a one-sided vertical is kept as one head.
- **C. Inputs at the schema's bounds.** A singular step with very large valve loss coefficients, and overflowing cracking or held heads.
- **D. A2's leftovers.** Convergence wording only, no solved values.

**How it was designed.** For each area one designer reproduced every item on `main` c0f9594 (1.6.6), prototyped the options in a scratch copy and measured them on both OpenBLAS kernels where the result can depend on them. One reviewer per area, who did not design it, re-ran the reproductions, wrote the tests first from the design's text and tried networks the designer had not. §9 has what the reviews changed. Every number in this proposal was measured unless it says otherwise.

**Already decided, not re-opened.**
- D9: a pump started from rest reaches the lowest stable root. It does not keep the zero-flow balance on a curve that rises at zero flow (1.6.6). CS-2: a pump whose head across it is above its shutoff head is held at no flow.
- D10: a system-curve point claims a vertical only where it shows it (SC-3, 1.6.3: "a claim must be shown"). A point with no claim keeps the head its solve found.
- D13: results within D6 are the same answer. A solver change is accepted by the reference suite, the corpus comparison and the three fuzz profiles, with no converged solve lost.
- D14: nothing is released. `schemaVersion` stays 1, and no compatibility shim is added.
- GOALS §4.6: always solve, and flag what is physically invalid. Refuse only where no meaningful answer exists.

**The designers' calls.** Each is reversible under D14 and will be in the report to the owner.
1. **One method version for the branch, 1.6.7.** The slices are built in sequence on one unreleased branch, as A1 and A2 shared 1.6.3. Each slice amends the one changelog entry. Slice D changes words only; its items join the entry because the branch bumps anyway. A new `openHeadBound` value is a response addition, like 1.6.2's limit points, so it is a patch.
2. **`openHeadBound: 'both'`** (§6.2). Where every head holds at a flow, the charts draw a vertical line across the whole plot, and the words say that any head holds there. This extends C1's vertical (open-defects-2 §2: a ray to the axis edge, words from the API's range). It is the web's default under D14, not a product question: the API states a fact, and the drawing follows C1.
3. **Claims follow what is measured.** "The first running point" is worded as the first crossing found at the scanned flows (§4). Every vertical the system curve gains is certified by fixed-level probes, and every guard that removes a claim is measured for the true claims it loses.

**Not built: they need the owner** (§8).
- A-3: which state a parallel or series station at its shutoff head reports.
- D7c: whether a dead-headed pump keeps its physically-invalid flag.
- SB-2's hint: whether the convergence card offers its isolation hint for the valve a plain singular step names.
- D5: whether custom fluids below about 1 kg/m³ stay accepted.

## 2. Slices and order

| # | Slice | Items | Solved values | Tier |
|---|---|---|---|---|
| 1 | **D. Words** (§3) | D1, D2, D3, D4b, D6a, D6b, D7 built; D4a and D5 left with corrected records | None: messages of solves that do not converge, PUMP_FLOW_REVERSAL's words for a dead-head, the card's list | 3 (messages are solved state); D1's web part is 2 |
| 2 | **A. First running point** (§4) | A-1 with the review's two convergence triggers; A-2 by measurement; A-3 and A-4 left | A retried, or zero-flow, fixed-speed pump on a curve rising at zero flow | 3 |
| 3 | **C. Schema bounds** (§5) | SB-1, SB-2, SB-3, SB-4, OP-1/OP-2 built; SB-5/OP-3 left | Solves that fail today on a bridgeable singular step or an overflowing cracking head; the plate's reading at a reported zero flow | 3 |
| 4 | **B-engine. Verticals** (§6.1) | B2-2, B2-3, B2-4, B2-5 | /system-curve and group limit points: new verticals, and over-claims withdrawn | 3 |
| 5 | **B-bounds. Limit and floor** (§6.2) | B1-1, B1-2, B1-3, B1-4, the web's `'both'` | Limit and floor of /system-curve; labels beyond them; new 'upper' and 'both' verticals | 3 |
| 6 | **B-closed. A cut closed from every start** (§6.3) | B2-1 | Limit points that are `not_converged` today where heads hold | 3 |

The order puts the outer-loop slices (D, A, C share `status.py` and `gga.py`) before the system-curve slices (`system_curve.py`). B-engine comes before B-bounds because the floor mirror and `'both'` use its move test, and its switch guard settles the one new corpus vertical B1-1 found (§6.2). B-closed needs both and is the only design not yet prototyped, so it comes last and starts with a prototype.

**Every slice:** tests first, each failing before the change; reference cases by a writer who does not read `services/` wherever a solved value changes; the slice's D13 proofs against the slice before it; an adversarial review; then a commit with its records.

## 3. Slice D: words

| Item | What a user sees on 1.6.6 | Decision |
|---|---|---|
| **D1** | The convergence card lists `oscillatingComponents` under "Kept switching state (open, closed, active)". In the 1.6.6 corpus, 278 not-converged projects have a non-empty list (280 ids), and only fuzzfc_10070 is a status oscillation. The rest are "no steady state", over-control, failed states and fallback returns. Every id is named in its message (280 of 280 in /solve, 7,002 of 7,002 in /system-curve points). An id that the message quotes and the list names is linked twice. | **Build.** The card lists them with the ids the message quotes, under "Named in the message:", once each, and drops the heading. The model descriptions say what the list is: the controls and branches the message names as the cause. The workbook's About row reads "Components and connections named in the convergence message" and lists the card's set, the ids the message quotes and then the list, each once (as built; the slice's review, D-web-1: the first label, "Components named in the convergence message" over the list alone, read "None" above a message that names components, §10). An API guard test checks that every id is in the message at each exit (cycle, outer cap, returning, retry, over-control, assigned flow). |
| **D2** | The still-converging rule's test 2 (remaining change ≤ 0.25 × the largest flow) rejects a slow, steady contraction far from the root (an active PRV's lagged velocity head, ratios 0.95–0.99), so the user reads "keep returning" where more iterations converge: two PRVs in series converge in 373, two in parallel in 724. | **Build.** `STEADY_DECLINE_SLOW = 0.75`: a window passes test 2 when every ratio is ≥ 0.75 and the smallest is ≥ the largest squared. Halving windows (about 0.5) stay out. Measured: 0 newly admitted windows that do not converge (180 targeted, and 79 in the reviewer's sweep of 336 solves). The estimate can be short (up to 1.37×: the 0.03 m spool estimates 2,049, needs 2,814). The words are conditional ("at those rates") and stay true. The records must not say the estimate is never short. Ships with D6a. |
| **D3** | The estimate follows the largest energy residual alone, where another link can be farther outside its own tolerance (closed form: 215 estimated, 300 needed). Tolerances differ by heads (ENERGY_TOL + 4ε·H) and also by a link's loss \|h(Q)\|. | **Build.** No number where some link is farther outside its own tolerance than the largest residual's link (cross-multiplied, ties included). The price, stated in the record: in the within-stop case such a solve goes back to the older words. |
| **D4a** | Estimates at small limits are too high (Newton's linear phase). | **Leave**, with the record: the words are conditional and true. The record does not lean on "underestimates never happen" (D2). |
| **D4b** | On the no-control path, "the solve was still converging … may let it converge" where only that inner solve converges, and no higher limit converges (assigned-flow seeds 20072, 20297, 20306, 20865, measured at every limit to 1,000: each ends with no steady state above its stops, but 20072 ends at its iteration limit at 13 to 17 first). | **Build**, scoped: where the network has elements with status rules, "the solve in the statuses reached was still converging …; raising Maximum iterations (at most N) may let it converge, after which the status rules may change those statuses". Where it has crane-model tees or wyes, whose losses the outer loop updates, "the solve in the branch losses reached … after which the branch-loss updates may change those losses", and with both, "the solve in the statuses and branch losses reached … after which the status and branch-loss updates may change them" (the slice's review, D4b-branch-updates: a crane wye stopped at 11 ends with an unsupported flow pattern at every limit from 12 to 1,000). A network with neither keeps today's words, which are true there. |
| **D5** | Heads of 1e7 m or more (densities below about 1 kg/m³) quantise the window, and the older words stay. | **Leave**, correcting the record. Measured with D2: none at lifts 0 to 1e6 m; 3, 2 and 4 of 42 at 1e7, 1e8 and 1e9. Pumps can raise water to a few 1e6 m, not 1e7. Whether such densities stay accepted is the owner's (§8). |
| **D6a** | A window that falls by less than one three-digit step prints as a rise. | **Build** as the review corrected it: print the first and the last value at one common number of significant digits, the least at or above what the last needs at which the two prints differ, re-checking `_apart`'s constraints at that precision. Rounding is monotone, so the printed first is above the printed last. Tests: the designer's window and the reviewer's three counterexamples. |
| **D6b** | `_apart`'s fallback `repr` can end in a 5 just past its third digit (1.015e-14). | **Build**: print more digits of the exact decimal until the side shows; an exact dyadic tie keeps `repr`. |
| **D7** | A dead-headed pump is told "flow would reverse, and the pump's check holds it at zero", and both sides closed "the system head exceeds its shutoff head". Both are false behind a PRV its rule closed. The words are on every PUMP_FLOW_REVERSAL with a side closed off: 358 in 326 corpus projects (182 discharge, 105 suction, 71 both). | **Build** neutral words in the API and the web: "its discharge is closed off, so it runs dead-headed at its shutoff head (32 m at speed 1) and is held at no flow"; "both its sides are closed off, so it is held at no flow (its shutoff head: …)". The chart note: "This pump is held at zero flow (see its flag)." The code, severity and details are unchanged. The flag policy is the owner's (§8). |

**Proofs.** The corpus at its own settings: exactly the 358 D7 messages differ, numbers masked equal; nothing else. The corpus at Maximum iterations 25, and at Tolerance 1e-5 with 15: the message differences are counted and each kind checked word for word. The /system-curve and group dumps: message differences only. The three fuzz profiles: identical results. D2's precision: no newly admitted window that never converges, on the PRV, series and parallel families and on a fuzz sample at limits 11–50, each re-solved from the same start to 5,000 iterations, with needed/estimate recorded. Web: Vitest, `pnpm check`, lint, and the e2e files that read the convergence card.

## 4. Slice A: the first running point

**The cause (measured).** In the GGA Jacobian a non-pipe link's slope is floored at 1e-6 × Σ of the adjacent pipe slopes. A running pump on a rising part of its curve has dh/dQ < 0 and gets that floor, so Newton's step on its flow is the residual over a tiny slope: very long, with the residual's sign. At a tie the residual at Q = 0 is round-off, and the LU's last bits pick forward or reverse; those bits differ between kernels. The retry inherits this. 1.6.6's stuck step starts at s·x_peak, where H′ = 0, and the same floor can jump past the first root. After a jump the iteration settles on whichever stable root it lands near.

**The search.** The pump's own head balance is m(Q) = s²H₀(Q/s) − (EGL_d − EGL_s), with the right-hand side from the outer loop with the pump's flow forced, as for its system curve.
- **Scan:** the curve's points at speed s, plus 3 interior flows in each rising piece (4 equal parts). The first point with m ≤ 0 closes the bracket. If the first point already has m ≤ 0, halve toward zero, up to 12 times.
- **Refine:** brentq, xtol = 1e-8 × s·x_last, each evaluation warm-started from the bracket's low end.
- **Then:** the open state is solved from that forced solution's flows.
- **Fallbacks:** where the scan finds no crossing, or a forced solve has no head, 1.6.6's path runs unchanged.
- **Inputs passed through:** the caller's forced flows, forced links, held-open valves and open valves reach every forced solve. Those solves run with the search off, so searches never nest.

**Where it runs (triggers).**
- **T1, at a retry:** `_no_fixed_point` retries exactly one fixed-speed pump, and no hold is decided in the same step. (Searching there discarded a held pump's start, measured.)
- **T2, at convergence:** exactly one open fixed-speed pump on a curve rising at zero flow is at |Q| ≤ Qtol with no retry. This was the review's finding: a tie line inside a 2-tee Crane ladder converges straight to 0.0 on one kernel.
- **T3, at convergence, closed tie:** one closed fixed-speed pump on a rising curve whose gain is within a round-off band of its shutoff head. Built only if, measured with the band in place, no converged answer is lost in any family. Otherwise A-2 stays as recorded.

Speed-controlled pumps (D11) are never retried or searched.

**The chain.** `run_outer_loop` runs, in order:
1. the search run;
2. where a search ran and that run did not converge, 1.6.6's loop with the search off;
3. that loop's own fallback to 1.6.5's loop.

Every run's Newton iterations count, each forced solve's included. A 1.6.6 converged answer cannot be lost. The cost is bounded by the 45 s budget, so a near-budget solve can now end with the budget error (a 503), where a system-curve point would degrade to "not computed".

**Measured on the design's prototype (T1 only), both kernels.**
- **The 715 retry networks of the 1.6.6 families:**
  - splits 114 → 13;
  - converged answers 0 lost, 348 gained;
  - the 1,374 line answers: 1,371 at the first root (each checked with brentq on the families' own PCHIP and Colebrook, within 1e-6) and 3 no_flow (the closed ties, A-2).
- **All 3,284 family networks:** splits 170 → 69 (lines 16 → 0, rand_lines 88 → 3; stations unchanged at 60 + 6).
- **The k166 sweep:** only hump2a_line changes, 0.033061 → 0.015888, on both kernels. D9's own hump example moves to its first root.
- **The corpus:** identical apart from c37's P1 system curve at round-off (2.27e-15).
- **The fuzz:** unchanged by construction (its curves fall).
- **Cost:** median 15 forced solves per search, about +28 % Newton iterations over the searched line answers. On a 40-rung Crane ladder, one search costs about as much as the solve itself.

The review's prototype adds T2: 8 of 8 ladder lines reach the first root bit-identically across kernels; 0 converged answers lost; 33 parallel answers move from "PA open at zero flow, PB closed" to one pump running.

**Words, and their limit.** "First running point" is a scan-grid result. A crossing pair (a stable root, then an unstable one) inside one scanned part is missed. The reviewer's line (0,30),(0.01,30.540683),(0.02,30.240683),(0.03,32.740683),(0.04,20) at the tie returns 0.03361, where the first stable root is 0.020024 and the next, unstable, is 0.020292. So the trace note, the methods item, the changelog and D9 say "the first crossing at the scanned flows: the curve's points and four equal parts of each rising piece". A certified scan is in Later (§7).

**Left.**
- **A-2, a closed tie** (3 of 3,284), unless T3 is measured lossless.
- **A-3, stations at a tie.** Which valid state a station reports is the owner's (§8).
- **A-4, held pumps on a later root.** The design counted 12 of 3,016 line answers. The review found that curves with a dip above the static head commonly reach a later root on the hold path (82 of 119 random dip lines, on every kernel). A search at every hold costs more than twice the Newton work on ordinary held pumps, and the 4-part scan fixes only 12 of those 82. Recorded with these counts.

**Tests first** (each fails on main):
- three ties on both kernels in subprocesses: two_maxima 2 m + 2 m at R2 32 m → 0.01456179; 30/31/29/36/20 10 m + 20 m → 0.01235223; late_peak_end 10 m + 20 m → 0.01016493;
- the hump at 31.95 m → 0.0158877;
- the solve's flow lies at the first + to − crossing of its own /system-curve;
- the tie line plus a 2-tee Crane ladder on both kernels (T2);
- mechanism tests:
  - with the search patched off, the answer is 1.6.6's bit for bit;
  - a search run that does not converge leaves 1.6.6's answer, with both runs' counts;
  - no nesting;
  - no search for two retried pumps or with a hold in the same step;
  - the caller's forced flows, held-open and open valves reach the forced solves;
- the scan-miss line, asserting a crossing at the scanned flows and recording that it is not the first root.

The two 1.6.6 mechanism tests are rewritten with the search patched off, and keep their assertions.

**Reference cases** (independent): lines with several stable roots, each pinning the smallest flow where the PCHIP head minus the Colebrook system head turns from + to −:
- droop_then_rise;
- two_maxima at 32 m;
- the hump at 31.95 m;
- 30/31/29/36/20 at 32 m.

**Proofs.**
- The D13 set, plus pump_group_check, scenario_check and goal_seek_check.
- The 1.6.6 families and the k166 sweep on both kernels: splits, lost and gained answers, each answer's root against brentq.
- A timing record on the Crane ladder.

## 5. Slice C: inputs at the schema's bounds

| Item | Decision |
|---|---|
| **SB-1** (singular step, a nearly closed valve before a dead end or an assigned flow) | **Build the re-run**, with the review's changes. Where `run_outer_loop` ends not converged and some inner solve met a singular step on which a bridge step is available, the loop runs again with bridge steps. Every dangling bridge is cut (Tarjan's bridges from the ground, every fixed or held head one node), and the far part's head is set by the bridge's own law at its new flow: the exact Newton step solved block by block, with the bridge's equation solved exactly. The re-run's answer stands only if it converges. Where it does not, and the first run ended on a singular step, the re-run's message stands if its reason differs: a reversed check valve or an active PSV beyond the valve then reads "no reservoir … reaches", where today's blames the valve. Counts include both runs. Every solve that converges today is bit-identical by construction. Measured: 168 of 903 scan networks fail on main and all converge within their closed form; 0 of the 735 that converge change; 1,500 fuzz seeds and 191 corpus projects identical. Still failing, and recorded: two nearly closed valves in parallel into one dead part (a 2-edge cut), and plugged_branch at c = 1e240 and 1e274. |
| **SB-2** (the plain "singular matrix") | **Build** the facts, which are true without a threshold. The link whose weight is the smallest share of a column sum, in ulps of the other weights there, with its slope and flow. The iterate's largest flow and where it is. These go into the message and into NOT_CONVERGED details (`singularStepWeakestAt`, `singularStepWeakestShare`, `singularStepLargestFlow`, `singularStepLargestFlowAt`, finite values only). The web links the quoted ids through D1's list; no new web text. |
| **SB-3** (an active check valve whose cracking head overflows) | **Build**: such a valve starts closed, and no head can exceed an infinite cracking head, so it stays closed. This is the true state, continuous with the finite side of the edge. Words: the cracking head Δp_c/(ρg) at that pressure and density is above the largest double (1.79769e+308 m). No "inf" in any text; `crackingHead` is left out of the details. The closed-off case's ISOLATED_SECTION flag splits as for a closed valve, a D13 zero-flow label. |
| **SB-4** (an active PRV or PSV whose held head overflows, or whose balance at it overflows) | **Build** the note. Where the loop ends not converged, it names each active PRV or PSV whose active inner solve diverged on its held head, or on a balance at it, and which the loop left out of that state, with that solve's message, before the final reason. Refusal is rejected: 4c converges with a meaningful answer, and 4e's held head is finite. |
| **SB-5/OP-3** (a plate up to 2 ulps past rule (d)'s edge) | **Leave**, recording the new measurement: up to 2.0 ulps; 85 of 5,400 plate-fluid pairs, all at β ≥ 0.9, 51 of them realistic plates, harmless since their K is far from any bound. |
| **OP-1/OP-2** (the reading at a reported zero flow: null, or 0 Pa beside the whole head) | **Build**. Where the reported flow is 0, the solved head loss h is not 0 and the plate has taps, the reading comes from h: Δp = ρgh(1 − β⁴)/((C_Mβ²)((C_Mβ²)·K)), with K at C_L. This is an exact rearrangement of D20's eq. (1) at one flow. The trace's vena drop comes the same way, with a note that the flow is a round-off flow reported as 0. Review changes: a plate on a dead-end link reads exactly 0 (the dead set from `reported_flows`); a negative h at a reported zero flow raises the reverse-flow CORRELATION_OUT_OF_RANGE, as a negative flow does; the formula's finiteness is tested on the 449 bisected edge plates. `orifice_check`'s reading rule uses the same formula at q = 0. |

**Tests first**, from the design's 12 (11 fail on main) and the review's networks.
- SB-1:
  - six cases converge to their closed forms;
  - the parallel pair still fails and is named;
  - a failed re-run keeps today's message bit for bit, or the re-run's where its reason differs;
  - the bridge step against an exact Fraction solve.
- The six tests in `test_singular_step.py` that pin today's failure keep each naming assertion on a network that still fails (a reversed check valve added), and gain the converged form. No assertion is deleted.
- SB-3: forward and reverse; the words; the closed-off case.
- SB-4: 4a, 4b, 4e; 4c, 4d and 4f unchanged.
- OP: the documented plate, water at C 1e-14, the dead-end plate, the reversed head.

**Reference cases** (independent):
- a nearly closed gate valve before a plug, and before an assigned flow;
- the overflowing check valve, both ways;
- the plate's reading at a reported zero flow, as a derivation with an HTTP test like C15–C18 (about 97,952.9 Pa for the documented plate).

**Proofs.** The corpus, the three fuzz profiles over all seeds (failing seeds that now converge pass the self-check and the EPANET comparison), orifice_check, goal_seek_check --sample 400, scenario_check, pump_group_check, and the Haswell kernel on the SB-1 scan.

## 6. Slice B: the system curve's limits

### 6.1 B-engine (B2-2…B2-5)

**One move engine**, `_moves_freely(direction)`. It replaces `_free_to_move`'s all-at-once move.
- **Constraints, not joins:** every one-way element at zero flow (check, relief, FCV, PRV, PSV, pump).
- **What moves:** only the pump parts the cut, or the valve held active, frees, one at a time.
- **Pockets:** a pocket an element would change for is dragged along.
- **Refusals:** the test refuses only where an anchored part, the other pump part or the moving part itself bounds the move.
- **Closed PRV or PSV:** one moved away from opening keeps its status.
- **Open PRV (PSV):** one passing flow inside a rising (falling) part, at a bridge, turns active, and its held side stays put. **Phase-1 check** (the review's fix): before that held side is detached, every link still moving is checked, skipping only that valve's own verdict.

| Item | Decision |
|---|---|
| **B2-2** (`_free_to_move` refuses true rays: pockets, an open PRV at zero flow, both parts moved) | **Build** the engine. 27 true verticals were admitted in 1,500 random networks, each probe-verified, with none false once the phase-1 fix is in. The phase-1 fix withdraws the reviewer's network DET, whose claim depended on component order. fuzzaf_20685 PU7 stays one head: heads 0.0097 m lower hold, within D6. |
| **B2-3** (`_lower_may_hold`'s five refusals) | **Build** the refinement. A pocket stays put unless an element at its switch drags it. A PRV (PSV) active at zero flow whose outlet's part falls (inlet's part rises) against an anchored other side is restored to its held state. Relief valves OPEN at zero flow join `_REOPENING`; its docstring is corrected, since their rule is relative, check-like with h_set. The cut's elements start closed and reopen only where the move forces them. All five layouts become verticals (closed-form feet 11.2069, 16.2009, 1.2009, 11.2069 and 46.2009 m). The relief layout is a fail-first test. |
| **B2-4** (`_close_cut` reads the inner solve's topology check) | **Build** `_anchored` in `_close_cut`. The review reproduced the component-order dependence the roadmap describes. In network ORD2, main flips between one head and a true vertical by the order of a PRV and the pump. A result-level test runs both orders. The changelog says a component-order-dependent result is fixed. |
| **B2-5** (the switch claim never asks whether the freed pressure can move: network Q3) | **Build** the guard with the engine, for FCV, PRV and PSV switches. Where it refuses at a held-open FCV, `_held_open_switch` returns the held state's head. Measured: Q3 and the review's Q3DET become one true head (a segment holds, about 7.95 m). The corpus loses 1 true ray (fuzzfc_10640 PU11), and the templates 2. The group dump shows 3 one-member duty points changing (fuzz_2237, its copy unit_seed2237, fuzz_2970). The rule for a guarded switch meeting a known duty is settled in the build. A duty that holds above the kept head is evidence of a segment, not of a disagreement. The duty check says so ("a control at its switch: heads from the curve's up to at least the duty's hold"), and pump_group_check classes it with an explained category, with no violation. Q3's pin is at +10 m, not +8. |

**Tests first:**
- the dead-zone standby;
- gentpl seed 1125 copied;
- the five layouts, and the relief check;
- ORD2 in both orders;
- Q3, and Q3DET in both orders;
- fuzz_2237's and fuzz_2970's shapes for the duty check;
- DET in both orders and the existing refusals (Q1, Q2) as guards.

Each new vertical is pinned by a /solve on a steep curve 1 m below its foot (does not hold) and 100 m above (holds).

**Reference case** (independent): the double check, or the foot check with a standby pump and discharge check, with its closed-form foot; Q3 with its segment.

### 6.2 B-bounds (B1-1…B1-4)

| Item | Decision |
|---|---|
| **B1-1** (SC-1: the limit is the smaller of two cuts, not the maximum flow) | **Build** the true maximum flow on the arcs `flow_limit` already builds, in exact arithmetic (`fractions.Fraction`). The assigned flows go through a super-source and super-sink (Gale 1957): Qmax = maxflow({σ, discharge} → {τ, suction}) − P, and floor = P − maxflow({σ, suction} → {τ, discharge}). The review measured Edmonds–Karp at 1.5–1.7 s for one call on a schema-legal chain of 497 demands (main 2.3 ms). So first contract every arc unlimited both ways, a finite cut never crossing one, and net the assigned flows within each contracted node. Then run the max flow on the condensed graph, cache the FlowLimit per request and pump, and add a timing test at the schema cap with many assigned flows. Where today's two-cut bound is already the least, the object is kept as it is. The AC-1 guard stays, tested with a hand-built two-cut FlowLimit. Measured: 87 corpus pumps tighten; 0 of 3,567 grid heads change; every relabelled point is one with no steady state; 0 mismatches against an LP on all 5,244 pumps. The one new corpus vertical (fuzzfc_10693 PU7, openHead 501,143 m) is uncertified, and B-engine's guard settles it. |
| **B1-2** (SC-2: floor equal to the limit with FCVs) | **Build `'both'`.** At a floor equal to the limit, every FCV of both cuts is held open together. Each held FCV is checked at its setpoint or below (AC-1 for all, the review's finding). A ray is found on each side with the engine. The design's extra guard is dropped: it rested on a premise the review's pins refute. floor_eq_limit_fcv_prv truly holds every head, so its test asserts `'both'` where the engine admits it, or one head labelled a conservative refusal. |
| **B1-3** (the floor mirror) | **Build**: the engine and `_closed_at_limit` with direction −1, run at the floor and giving an `'upper'` vertical. The known backstop is mirrored. 10 corpus floor points and 6 one-member duty checks flip to agree. The refusal case is overflow_floor with a PSV (300 kPa) between T1 and D1, a true segment. The words test gains the floor's marker phrase ("at this flow, the floor, "). |
| **B1-4** (floor equal to the limit with both cuts passing nothing) | **Build `'both'`**, from the same state: the limit's cut moves up and the floor's down. It occurs in the corpus at fuzzaf_20065, 20474 and 20590; their duty checks flip to agree. `_two_floating` is not a physical bound: /solve holds the flow at heads from 1 to 25 m. Its unit test says `'both'` where the engine admits it, or else a conservative refusal. The refusal reference case is a truly bounded network: H2 with a PRV between TS and the suction (250 kPa, R0 40 m). |

**Model and web.**
- **API:** `openHeadBound` gains `'both'` (SystemCurvePoint and the pump-group models), and `_on_vertical` agrees on any rise. The methods sentence describes the least cut, the floor's vertical and the two-sided case.
- **Web:** `RayBound`, `pointRay`, the ray plugin (bottom to top), the readout and table cells ("any"), the tooltip and the group chart's duty words. `system-curve-text.ts` gets the floor's marker and the words "any head holds". `pnpm gen:types`.
- **Older webs:** an older web shows a gap with the API's sentence, which is acceptable under D14.

### 6.3 B-closed (B2-1)

At the limit, where the cut's elements stay closed from every start, the point is `not_converged` (networks E, J, J2, G2b; fuzzaf_20412, 20463, 20664). The design, not yet prototyped, is an anchor probe:
- give the forced link's freed port a virtual fixed-head node at candidate levels (each bordering element's switch level);
- keep a level where that node passes no flow;
- run the engine's tests from that state;
- report `'lower'` (G2b, 20463, 20664) or `'both'` (E, J, J2, 20412).

The slice starts with a prototype measured by probes. It is built only if every claim it makes is certified and no point loses a head. G2b's foot in closed form is 7.676 m.

## 7. Later

- A certified first-root scan. On a rising piece, with a system head that does not fall with flow, m has no crossing on [q_i, q_{i+1}] when H_pump(q_i) > H_sys(q_{i+1}). Bisect the parts that bound does not clear.
- A search at every hold (A-4), if multi-hump catalogue curves appear in real projects.
- SB-1 for 2-edge cuts: nearly closed valves in parallel into one dead part.
- `/solve` does not converge where two FCVs at their setpoints both close a floor equal to the limit (SC-2's case; fixed-status pins show the steady states exist): a status-logic item under D13.

## 8. Questions for the owner (none blocks this work)

1. **A-3.** When two pumps in parallel or in series sit at their shutoff head and the rules keep more than one state (one runs and the other is held at no flow, either one, or both run), which should the solve report? The options are the state both started together reach, or the one a start order gives (the duty pump first, as D24's stop order).
2. **D7c.** A pump dead-headed behind a valve its own rule closed is reported "no flow" with PUMP_FLOW_REVERSAL (physically invalid). A pump behind a valve the user closed runs at zero flow with no flag. Should a dead-head be flagged as invalid, as a design check, or not at all?
3. **SB-2.** Should the convergence card's hint ("If 'VB' is meant to be closed, set its status to 'Closed (isolated)' …") also appear under the valve a plain singular step names as the smallest share?
4. **D5.** Should custom fluids below about 1 kg/m³ stay accepted? There, heads near 1e7 m and above quantise the convergence words.

## 9. Review record (design)

The five design reviews (2026-12-15) re-ran every reproduction and found no reproduction false. What they changed:
- **A.** T2 was added: the design searched only after a retry, and a tie pump converging straight to zero flow was missed. "First" is now worded to the scan (the scan-miss line). A-2 gets T3 (a convergence trigger) in place of a band in `pump_status`, which lost 37 station answers. A-4's count was corrected (dip curves). The search's forced solves now get the caller's open and held-open valves. The cost of a search inside the solve proper is stated.
- **B1.** Edmonds–Karp was too slow with many assigned flows (about 6× understated): contraction, caching and a timing test were added. B1-2's extra guard and B1-4's `_two_floating` "PRV bound" rested on premises the review's pins refute (heads down to −50 m and from 1 to 25 m hold). The AC-1 check covers every held FCV. fuzzfc_10693's new vertical is uncertified.
- **B2.** DETACH made a false vertical (DET), fixed by a phase-1 check. B2-4 does reproduce (ORD2). B2-5's guard changes 3 group duty points, and fuzz_2970 failed pump_group_check: a duty rule was added. The relief addition needed a fail-first test. Q3's pin was moved to +10 m.
- **C.** SB-1 keeps the re-run's message where its reason differs, keeps every naming assertion on a network that still fails, and states the 45 s risk. OP: dead-end plates read exactly 0, and a reversed head is flagged.
- **D.** D6a's `_first_above` rested on a false premise; it is replaced by a common precision. D2's estimate can be short (up to 1.37×). D1's count is 278 projects. D3's root cause includes \|h(Q)\|. D4b's words still advise a raise, so the scoped clause was added. D5's record was corrected.

## 10. As built

(Filled in per slice.)

### Slice D: words (2026-12-15, `METHOD_VERSION` 1.6.7)

Built on `claude/kind-wozniak-oui7h9` as `3e1a94f` by an API implementer, a web implementer and an integrator, with D7's and D2's reference cases by a writer who did not read `services/`; then an adversarial review of `3e1a94f`, each finding verified or refuted by another agent, and one round of fixes (below). The 1.6.7 changelog entry (`services/solver/version.py`) states each change. Words only: no flow, head, pressure, status, iteration count, flag code or flag detail of a solve changes, nor any value, reason code or component list of a point of a system curve or a pump group's curves.

**What was built, item by item.**
- **D1, the list and its descriptions** (`models/results.py` `ConvergenceReport.oscillating_components`, `models/api.py` `_REASON_DESCRIPTION`, `models/pump_groups.py` `component_ids`, `status.OuterLoopResult`, `system_curve.PointReason`; web `ConvergenceStatus.svelte`, `flag-text.ts` `convergenceNamedIds`, `export/about.ts`). The descriptions say what the list is: the controls and branches the message names as the cause (statuses that oscillate or still change at the outer limit, active controls whose fallbacks the status rules return from, a solve still converging included, controls over-controlled or alone feeding assigned flows they cannot pass), each named in the message, which can name more. The card's "Kept switching state (open, closed, active)" block is gone: the list joins the ids the message quotes under "Named in the message:" ("Also named in the message:" after a list under words of its own), each once. A guard (`test_convergence_named.py`) checks that every listed id is named in the message at each exit: a cycle, the outer cap, the rules returning to a failed state (a solve still converging included), a retried open state that fails, fallbacks to states already solved, over-control and a control alone feeding assigned flows, and in /system-curve points and a pump group's curves; the retry exit and the group curve are reached by monkeypatching, since no natural network for them was found.
  - *Deviation, the About row* (the review's D-web-1). As decided, "Components named in the convergence message" over the report's list alone read "None" directly above a message that names an assigned-flow node and the check valve closed around it, and left out an assigned-flow node beside an over-controlled valve. The row is now "Components and connections named in the convergence message" and lists the card's set (`convergenceNamedIds`: the ids the message quotes in the case as solved, then the list, each once; "None" only where both are empty), "connections" because a message can quote a pipe connection (a diverged law at 'L1'). The verifier had refuted the finding as a defect (§3 decided the label); it was taken in because the label must be true of the row. On slice D's corpus dump (384 not-converged projects) the row changes for 383: from "None" to the quoted ids in 106, and with ids beyond the list in 277 (each quoted id counted as a project id; the dump holds no inputs). The export fixtures change in that label only, since every fixture case converged; `test_web_export_fixture.py` rebuilds the row in Python from the API response and the project as solved.
- **D2** (`gga.STEADY_DECLINE_SLOW` = 0.75 in `steady_decline`'s test 2), as decided; its docstring keeps the measurements of §3 and says that the estimate can be short (up to 1.37 times) and that the words never say it is enough.
- **D3** (`steady_decline`'s `energy_farthest`, set in `_solve_gga` by \|e_j\|·tol_max > \|e_max\|·tol_j for some link j), as decided; a tie of the largest residual on a link with a smaller tolerance counts as farther out, which is how "ties included" was read. The price is stated in the changelog and the docstring.
- **D4b** (`status._ruled`; `_converging_words`'s `statuses` and `branch_losses`). Where the estimate goes past the schema's largest, the words read "raising Maximum iterations to its largest (1000) may let it converge (though the estimate goes past it), after which …".
  - *Deviation, the branch losses* (the review's D4b-branch-updates, confirmed). As first built the words were scoped by status rules alone, so a network with crane-model tees or wyes and no element with a status rule kept 1.6.6's words, though the branch-loss updates act once the inner solve converges: `test_m3_solve`'s crane wye with R3 at 1,000 m stops at 11 still converging and ends with an unsupported flow pattern (13 inner, 2 outer iterations) at every limit from 12 to 1,000. The words now name the branch losses reached too, where the outer loop updates them (`initial_branches`): "the solve in the branch losses reached …, after which the branch-loss updates may change those losses", and with both, "the solve in the statuses and branch losses reached …, after which the status and branch-loss updates may change them". The same network with a crane tee converges at every limit from 12 (18 inner, 3 outer). A network with neither keeps the words of 1.6.6.
  - *Record corrected* (the review's D4b-record-20072). Measured at every limit from 10 to 1,000, none of the four assigned-flow seeds converges at any limit: 20072 is still converging at 12, ends at its iteration limit at 13 to 17 without the still-converging words, and with no steady state from 18; 20297 is still converging at 11 and 12, with no steady state from 13; 20306 and 20865 at 11, from 12. The changelog and the docstring had said "no steady state at every higher limit" of all four.
- **D6a** (`status._window`), as the review of the design corrected it; within the stop the stop tolerance prints at the same common precision, so the words never print the last value above a stop they say it is within, and in the fallback a tolerance that is the same double as the last value prints as the last does. `_apart` is `_window` with a first value of +∞, one print loop. An independent sweep of 299,485 random windows found no violation.
- **D6b** (`status._exact_enough`, `_past_a_five`), as decided. The review's D6b-changelog-scope (confirmed): the changelog now says that this print happens only where the value's three-digit print equals its window's first value's or the tolerance's, every print of 4 to 15 digits being the passed-over tie; elsewhere such a value prints at three digits, as before.
- **D7** (`results._Mapper.no_flow_flag`, `pump_result`; web `flag-text.ts`, `pump-chart.ts` `chartNotes`), as decided; the web's sentence for a dead-head with no `closedOff` ("One of its sides is closed off, …") drops "by its check" too. `results.ts` `noFlowDetail` keeps its fallback "(held at zero by its check)", reached only without a usable flag. The review's D7-changelog-count (confirmed): the count now goes with the messages that change, not with the false case: 358 flags with a side closed off in 326 corpus projects on 1.6.6 (182 discharge, 105 suction, 71 both), of which the verifier found 229 in a section with a control valve, 124 in one with check valves only and 5 in one with neither.
- *Not in §3, the card's numbers* (web `results.ts` `siText`; the review's D-web-2, confirmed, older than the slice). The card shows the message through `readableText` and `siText`, which printed every SI quantity at 4 significant figures in the display unit and so undid D6a there: the design's window read "from 0.01235 L/s to 0.01235 L/s … stop tolerance (0.01235 L/s)", and 0.1957 gpm for both values in US units (1.6.6's "from 1.23e-05 m³/s" read "from 0.0123 L/s to 0.01235 L/s", a rise). A rule per quantity (the API's figures, or those plus one or two) was measured and rejected: `%g` drops trailing zeros, so a first value printed with fewer figures than its last ("4.6e-12" beside "4.5999995e-12") showed below it, on the 3,000-window fixture 34 times in m³/h, 214 in gpm and 191 in ft with one more figure. Built: each quantity at 4 figures or, where 4 would show it as the same number as another quantity of its kind in the same text that the API wrote as another number, at the fewest more that tell them apart (`units.ts` `digitsApart`, the shown numbers compared as numbers), at most 15 (`SHOWN_DIGITS_MAX`: past 15 a converted value's figures are the conversion's rounding, 0.808 m reading 31.81102362204725 in where the exact value is 31.811023622047244…); where 15 cannot tell two apart, every quantity of that kind in that text keeps the API's number and unit. Measured over every text the web renders through `siText` from slice D's corpus dump and 1.6.6's system-curve dumps, in SI and US units, 3 flag texts and 2 convergence messages change, and 1 system-curve point text in SI (41 occurrences; 2 texts, 42, in US), each a pair that read alike at 4 figures, at most 5 figures shown, none kept as quoted (an FCV's "take 0.107491 m³/s" beside "'AF1' takes 0.107484 m³/s": 107.49 and 107.48 L/s where both read 107.5; a system head of 30.0025 m beside a shutoff head of 30 m: 98.433 and 98.425 ft where both read 98.43). On the 3,000-window fixture across 11 unit sets, 4,938 of 33,000 renderings keep the API's text, all beside API prints of 15 figures or more, and every other one keeps the API's order and tolerance side. The fixture `window-prints.json` is generated from `status._window` (`tests/fixtures/window_prints.py`, written by `pnpm gen:types`, `merge=generated`); `test_window_prints_fixture.py` fails while it is stale.

**Left.** D4a and D5 as decided, their records corrected (`loose-ends.md` §3, as built (A2); `roadmap.md`); §8's questions. The web's own sentence for a pump whose system head exceeds its shutoff head formats both heads at 4 figures each (`flag-text.ts`), so a rise of 30.0025 m against a shutoff head of 30 m reads "The system head across it (30 m) exceeds its shutoff head (30 m)" (pump 'PA' in the corpus); a `digitsApart` pair, as the orifice plate's text has, would fix it (in the roadmap).

**Tests** (each new one failing before its change; a test whose premise changed by design was rewritten to assert the new contract as strongly):
- Reference, by a writer who did not read `services/`: `tests/reference/test_messages_solver_limits.py` (4 tests; closed forms in `derivations_messages_solver_limits.py` from the suite's own laws). D7's layout D, a pump behind a PRV set to 5 m of water against a 10 m tank, and its foot-valve variant: zero flow, the heads of exactly the open-side ports, the valves closed, the details, and the words without a reversal, a check or a system head claimed; D2's two PRVs in series on 0.3 m spools, still converging at 100, and at 1000 converged with both active and every port EGL within D6 (a guard that cannot fail first). On 1.6.6 the first three failed on their words, every value assertion before them passing.
- API: `test_still_converging.py` (137 collected; D2's slow declines with halving windows kept out, D3's farther link, D4b's statuses, branch losses and both, on /solve and on a system-curve point, D6a on the designer's window and the review's three counterexamples, D6b's fallback; its parser of the words accepts the two new forms, so every test that parses them asserts which form it read); `test_convergence_named.py` (11, D1's guard); `test_pump_no_flow_flags.py` (a pump behind a closed PRV is not said to reverse); `test_methods.py` (the 1.6.7 entry's words, the review's corrections included); `test_window_prints_fixture.py` (2); `test_web_export_fixture.py` (the About row rebuilt independently).
- Web: `ConvergenceStatus.svelte.test.ts` (the flow and energy windows in SI and US units: the first above the last, the last above its stop or tolerance); `ResultsState` and `ResultsViews` (an id the message quotes and the list names linked once, under no cause); `flag-text.test.ts` (`convergenceNamedIds`; D7's sentences); `export/states.test.ts` (the About row's label and set); `results.test.ts` (property tests over the 3,000 windows in every flow and length unit and the US preset, unchanged four-figure prints where four tell the quantities apart, the API's D6 windows, the 15-figure fallback); `pump-chart.test.ts` (the chart note).

**Gates so far.** At `3e1a94f`: API pytest 8,280 passed; the slice's test files 206 passed on OpenBLAS's Haswell kernel too; ruff, ruff format, mypy, both data checks and `gen:types` clean; `pnpm check`, lint and Vitest (2,919 in 157 files) pass; `pumps-layout.e2e.ts` and `export.e2e.ts` on desktop, 62 passed, 2 skipped by viewport. After the fixes: API unit and reference suites 7,563 passed and 1 failed, `test_generated_files.py`'s merge-driver test on the new fixture, which its `.gitattributes` line then fixed (210 passed in the touched files after it); ruff, ruff format and mypy clean; `pnpm check` (888 files), lint, Vitest (2,930 in 157 files) and `gen:types` clean; `export.e2e.ts` on desktop, 6 passed and 1 skipped by viewport, before the 15-figure cap. On the slice's final tree: API pytest, the whole suite, 8,295 passed; ruff, ruff format, mypy (64 files) and both data checks clean; `gen:types` with no drift, every generated fixture unchanged; `pnpm check` (888 files, 0 errors), lint and Vitest (2,930 in 157 files) pass. The e2e files were not run again.

**Words-only check of the fixes.** The source of `3e1a94f` against the fixed one, on the 36 corpus projects with crane-model branches (with their system curves), at their own settings and at Maximum iterations 10, 11, 12, 13, 15, 20 and 25 (288 dumps): with the timestamp masked only message strings differ, 15 messages in 5 dumps (`unit_crane_backtrack_c37` at 11, `unit_crane_untested_29_5` and `unit_rich37` at 11 and 12), each the statuses words becoming the statuses-and-branch-losses words; none at the projects' own settings or at 25. The fuzz generator builds ideal wyes only, so the fuzz profiles' words cannot change.

**Proofs:** (filled in when the proof run completes).
