# Project library entries as scenario targets and goal-seek variables: design proposal

**Status: API slice built and deployed, web slice 2 built** (API 2026-12-19, branch `claude/library-scenarios`, merged as `88f6813` and redeployed; web slice 2 2026-12-20, branch `web/library-scenarios`; CLAUDE.md D15, D16, D22; §8 and §9 record where the builds depart from this design). Web slice 3, the goal-seek picker's library group, is built on `web/library-goal-seek` (§10). It was written against `e3e5810` (main after 1.6.7) by one designer, from D15, D16, D22, `project-library.md` §5 and §9.4, TSD §12 item 6, `services/scenarios.py`, `services/goal_seek.py`, `models/scenarios.py`, `models/goal_seek.py` and `models/project_library.py`. The design was first written as a Claude Doc for the owner's review ("Library entries as scenario and goal-seek targets: design pass", 2026-12-19); this file is its record in the repository.

**The owner's request (2026-12-19):** "Start the design pass", on the project library's next slice, which D22's answer 4 named ("entries as scenario targets in the next slice"). **The owner's answer (2026-12-19):** "Start building", on the design and its eight questions with the designer's pick for each (§6); every pick stands.

---

## 1. Summary

A scenario or a goal seek changes a project library entry once, and every element that uses it takes the new value in that case. The case solves bit for bit as the base project with that entry edited by hand. Nothing in the solver changes, `METHOD_VERSION` stays 1.6.7, and `schemaVersion` stays 1 with no migration (D14).

| Entry | Field | Scenario value | Goal-seek variable |
|---|---|---|---|
| Pipe spec | `innerDiameter` | number, m | yes, log scale |
| Pipe spec | `roughness` | number, m, or null for the material's cited roughness at the bore | yes, log scale, lower bound above 0 |
| Resistance entry | `value` | number, in the entry's own kind (K, Cv or Kv) | yes, log scale |
| Resistance entry | `coefficient` | the whole `{kind, value, referenceDiameter}`, replaced together | no, it is a group |

In the condenser water example, resizing the 25 pipes on spec PS1 becomes one change instead of 25 (a scenario holds at most 30).

TSD §12 sketched the target as `{kind: 'library', entryId}`. Ids are unique only within each list, and an id may be in both lists (`test_an_id_in_both_lists_resolves_in_its_own`), so the target names its list: two kinds.

## 2. Format

```json
{"kind": "pipeSpec", "specId": "PS1", "field": "innerDiameter", "value": 1.3716}
{"kind": "resistanceEntry", "resistanceId": "RS1", "field": "value", "value": 52000}
```

- Allow-list tables in `models/scenarios.py` beside `PIPE_FIELDS`: `PIPE_SPEC_ENTRY_FIELDS` (`innerDiameter`, `roughness`) and `RESISTANCE_ENTRY_FIELDS` (`value`, and `coefficient`, the group of `kind`, `value`, `referenceDiameter`), published in `x-override-fields` under `PipeSpec` and `ResistanceSpec`.
- Not changeable in a scenario: an entry's id, name, source, material, outer diameter, nominal size, and a K's reference bore alone. Entries are not added or removed in a scenario.
- Each value at most once per entry, and never `coefficient` with `value` (a value and a part of it).
- `GoalVariable` gains the same two kinds, with `innerDiameter` and `roughness` on a pipe spec and `value` on a resistance entry, published in `x-goal-variables`; `x-goal-seek-rules`' `uniqueBy` gains `specId` and `resistanceId`.
- `schemaVersion` stays 1; the schema-v1 fixture link is unchanged (no stored link uses the new kinds). `METHOD_VERSION` stays 1.6.7 (D15, D16: inputs change, calculations do not).
- One message changes for projects without a library: an unknown override kind's 400, and an unknown variable kind's, list five kinds instead of three.

## 3. Resolution

An entry change is written into the project JSON before validation, and the network build does the rest exactly as for the base: each pipe on the spec takes the case's bore and roughness (Farshad's at the new bore when the spec gives none), each valve or fitting on the entry K₀ (D/d₀)⁴ or the Cv/Kv conversion on its own bore, and everything that depends on a bore follows. Every entry rule checks the scenario's value (a 400 at the override's index, never quoting it). An entry the project lacks is `orphaned`.

Goal seek plans a variable with `plan_override` and writes each trial on the entry; the start is the case's value (a spec with no roughness starts at the roughness its pipes take); the network is built at each bound (a refusal there is the bounds 400 by index; one between the bounds an unusable trial); the reported `override` is the entry change, which applied gives the same state bit for bit.

## 4. Web

The library dialog becomes editable in a scenario for the allow-listed values (Changed mark, base value, Reset), element forms on a changed entry show the case's value marked, the Scenarios manager names entry changes by the trace's label, the goal-seek picker gains a Project library group, and the export's Scenario changes sheet gains the rows. Deleting an entry is refused while a scenario changes it.

## 5. Proofs

Tier 3: the reference cases by a tester who does not read `services/` (metamorphic equality with the hand-edited base; closed forms for a spec pipe's bore and a K entry at another bore; goal seek against brentq; the errors), the unit tests of the published tables, a corpus check of entry changes against the hand-edited base and of goal seeks on a spec's bore, the corpus comparison against `e3e5810` with no ignores, and the web's mirror patcher on fixture cases generated by the real `apply_scenario`.

## 6. Questions and the picks (all taken, 2026-12-19)

1. Which entry values a scenario can change: a spec's inner diameter and roughness, a resistance entry's value or whole coefficient.
2. A spec's nominal size and outer diameter stay the base's when a scenario changes its bore.
3. Swapping one entry for another everywhere ("use PS2 wherever PS1 is used"): the next slice.
4. The source stays; the trace says it describes the base value.
5. Roughness is searched on a log scale with a lower bound above 0.
6. A goal seek on an entry no element uses is a 400.
7. The API ships first, then the owner redeploys, then the web's editing.
8. Two override kinds, `pipeSpec` with `specId` and `resistanceEntry` with `resistanceId`.

## 7. Slices

1. API (this branch): the kinds, the allow-list tables, `plan_override`, goal seek's start and bound builds, the texts, the reference file, the corpus check; then the owner redeploys the API (D25).
2. Web, scenarios: the library dialog in a scenario, the element forms' marks, the Scenarios manager's names, the delete refusal's words, the export rows, e2e on desktop and phone.
3. Web, goal seek: the library group in the variable picker, default bounds and start, Use in goal seek from a trace, applying to the base or a scenario.

## 8. As built (API slice)

Built on `e3e5810` on `claude/library-scenarios`. Where it departs from the design, each departure is reversible (D14):

1. **The web reads and applies the new kinds in this slice.** The generated types widen `Scenario.overrides` and the goal-seek variables, so the web must handle the new kinds to compile. This slice gives the web what reading a project with them needs, and nothing that makes one: the `Override` and `GoalVariable` unions, `ChangeTarget` (`pipeSpec`, `resistanceEntry`), the mirror patcher (`applyScenario`, `valueOf`, `setValue` on the entry in its list), the problems located at their changes (an entry's own rules, `x-fields-by-value`, at the changes whose base value clears them), the change labels and value texts, the export's unit category, the goal-seek variable spec, and the library dialog's users (an entry change counts as a use, so Delete is refused while a scenario changes the entry). The editing UI is slice 2.
2. **The source sentence is the scenario note's**, not the library provenance note's: each element that uses a changed entry gets the scenario's note naming the entry and the value, ending "A project library entry's source describes its base values, not the scenario's." Nothing under `services/solver/` changed. The methods summary's Project library section shows the case's values (it is the effective project's) without a mark; the Scenario section names each change.
3. **A goal seek on an entry adds no element note**; the Goal seek section names the variable (`inner diameter of project library pipe spec "…" (PS1)`) and its values, and the result does not count the entry's users. *Changed since (branch `claude/keen-euler-h7e39q`, the review of the merges of 2026-12-19 and 20): every element that uses the entry carries the note (D16), since its trace gave the value found with the entry's source and nothing to say that the source is not the value's (D10).*
4. **An unknown entry in a goal seek is a 404** (`UNKNOWN_PIPE_SPEC`, `UNKNOWN_RESISTANCE`, with the other unknown elements), as an unknown component is; the design said only "not found".
5. **The corpus check is its own tool**, `tests/differential/library_scenario_check.py`, not a mode of `library_check`: it lifts each project as `library_check` mode exact does, draws entry changes, and compares the case with the base edited by hand (a patcher written there from the contract). Goal seeks on a spec's bore run there on every tenth project (`--goal-seek-stride`), not in `goal_seek_check`.
6. **`test_project_library.py`'s two tests of the old limit** (an entry as an override target or a goal-seek variable is a 400) used an invented `{kind: 'library', entryId}` shape, which stays a 400; the reference tester rewrote them to test that, and that the real kinds are accepted. No tolerance or expected value changed.

## 9. As built (web slice 2, scenarios)

Built on `88f6813` on `web/library-scenarios`. Where it departs from §4, each departure is reversible (D14):

1. **Edits go through the scenario edit path.** In a scenario the library dialog's form edits a draft of the case's entry; Save is one undo step through the same sorting as every scenario edit (`scenarioEdit`, its label "change pipe spec … in {scenario}"), which now reads the two lists: the same entries in the same order, each changed only in its allow-listed values, become entry changes (a value back at the base's removes its change); a name, a source, a material, a display value, a new or a deleted entry refuses the edit. A resistance entry's kind, value and K bore are one value, its `coefficient`: a value of the base's kind is stored as a `value` change, anything else as the whole coefficient, which takes the place of the value change (`partsOf` counts a key group's single-key entries as its parts, as a rating's values are its parts).
2. **The form marks against its draft.** Each scenario field shows Changed, the base value (the Scenarios manager's text) and Reset while the draft differs from the base entry; Reset puts the base value back in the draft (the whole coefficient when the kind differs), and Save then removes the change. Every other field is locked by the field mode, as an element form's are. In the base case the same fields name the scenarios that set their own value.
3. **The dialog in a scenario** shows the case's values, a note ("Changes here apply in {scenario} only, to every element that uses the entry. …"), "Change in scenario" on each card in place of Edit and Delete, no New, and on each entry the scenario changes "Changed in this scenario" with its base values. A trace's or a picker's way to an entry opens its form in a scenario too; a new entry asked for there shows the list.
4. **Element forms** show the case's entry, as they did, with "Changed by this scenario, in the project library." under a pipe's spec, a valve's entry and a fitting's entry the scenario changes, and "Change in the library" in place of "Show in the library".
5. **Unchanged from slice 1:** the Scenarios manager's names, the export's rows and Delete's refusal ("Scenario {name}, change N uses this spec.").

Proofs: `scenarios-library.test.ts` (the sorting, both kinds, refusals), `ProjectLibrary.svelte.test.ts` and `PipeSegmentForm.svelte.test.ts` (the dialog and the note), and a `project-library` e2e flow on desktop and phone (a spec's bore changed in the condenser example's winter case, the solve carrying the base's spec and the change).

## 10. As built (web slice 3, goal seek)

Built on `web/library-scenarios` (slice 2) on `web/library-goal-seek`:

1. **The picker** has a Project library group, after Pipes: each pipe spec an element of the case uses, with Inner diameter and Roughness, and each resistance entry one uses, with its value by its kind (Cv, Kv or K). An entry nothing uses is not offered (the API refuses it, §6 question 6). Labels are the Scenarios manager's ("Pipe spec PS1 “…” · Inner diameter").
2. **Default bounds:** a bore half to twice the case's; a roughness a tenth to ten times, at least 10⁻⁷ m, and on a spec with no roughness (the material's cited one, which only the server evaluates, D10) 1 µm to 1 mm, its "Now" saying that the search starts at the roughness its pipes take; an entry's value a hundredth to a hundred times, as a valve's resistance.
3. **Request and Apply:** the variables are sent as `pipeSpec` and `resistanceEntry` variables and read back from a run's request; Apply writes the value found on the entry in the base, or upserts the entry change in the scenario it ran on (a value equal to the base's removes it). A scenario's whole coefficient keeps its own when a value is applied to the base, and says so.
4. **Not built in this slice:** a way from a trace's mention of an entry to a goal-seek variable on it (built since, §11). No e2e flow: the component test drives the picker, and the request and Apply are unit-tested.

## 11. As built (Use in goal seek on an entry)

Built on `web/library-trace-variable`, the owner's "build the part that isnt built" of 2026-12-19. A project library card whose entry an element of the case uses offers **Use in goal seek**: the library closes (modals are never stacked) and goal seek opens with its New variable form on that entry, its value chosen when it has one (a resistance entry's), so a trace's mention of an entry, which opens the library on it, leads to a goal-seek variable in two presses. An entry nothing uses offers none (the API refuses it). A trace's own "Use in goal seek" still prefills a goal. Proof: a component test from a trace's mention to the variable added, and one that an unused entry offers no button.

## 12. As built (the review's low findings)

Built on `claude/keen-euler-h7e39q`, the owner's "fix the remaining open items" of 2026-12-28, after a review of the merges of 2026-12-19 and 20:

1. **Scenarios manager:** Show on an entry's change opens the library on that entry, in the scenario; it opened Settings.
2. **Results:** every element that uses a changed entry in the case solved is marked "changed" in the tables, and its trace's "Changed by this scenario" lists the entry's change.
3. **Goal seek:** a variable on an entry no element of the case uses any more, or whose every user has its own resistance among the variables, is flagged on its card and stops Run; the API refuses the second too (400, D16), where it ran a search that could not move. A roughness's lower bound must be above 0, published as `lowerAbove`. Use in goal seek with four variables already chosen says why it adds nothing, and is forgotten.
4. **Export:** an entry's change has the entry's id, its values exact with their kind (D17), and a roughness on the material's cited one says "Default".
5. **Ids:** a new entry never takes an id that a scenario's change or a goal-seek variable names, so neither attaches to an entry it was not made for.
6. **Checks:** a `coefficient` with a `value` on one entry (only a link can hold both) is a problem the web says before the API refuses it.
7. **Counts:** "Used by" in a scenario counts the elements that use the entry in that case; the base form's count leaves out the scenarios' own values, which saving does not change.
8. **Errors and Compare**, found by the review of this slice by an agent that did not build it: "Reset to base" beside a refused entry value removed every entry's change of that field in the scenario, and now removes that one; a topology issue of an element offers the reset of an entry change it uses, and a refused entry value has Show; Compare's default rows of an entry's change are those of the elements that use the entry, not the fluid's.
