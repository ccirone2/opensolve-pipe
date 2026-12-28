"""Check scenarios and goal seeks that change project library entries over the corpus (CLAUDE.md
D15, D16, D22; the library scenario slice, its design doc's "Proofs and tests").

    uv run python -m tests.differential.library_scenario_check [--workers N] [--only PREFIX]
                                                               [--goal-seek-stride K] [--out FILE]

A scenario override of a project library entry (``pipeSpec``: a spec's ``innerDiameter`` or
``roughness``; ``resistanceEntry``: an entry's ``value`` or whole ``coefficient``) is written on
the entry before the project is validated, so the case is the base project with that entry
edited by hand, and every element that refers to the entry takes the value. So for every corpus
project (``corpus.items()``, its scenarios dropped):

1. its values are lifted into the project library as ``library_check`` mode exact lifts them
   (every distinct pipe definition a spec, every valve resistance, Crane default and fitting
   ``kOverride`` an entry), giving the base B;
2. changes of B's entries are drawn, deterministically by the project's name (``draws``): each
   spec's bore times 0.93 or 1.07; a custom spec's roughness times 1.6, and on every third spec
   of a library material its roughness set to null (the material's Farshad roughness at the
   bore); each entry's value times 1.3 or 0.75, and on every fourth entry its whole coefficient
   replaced (a K or Kv by a Cv, a Cv by a Kv, with a value of the same order). At most
   ``MAX_OVERRIDES`` (30) changes, one scenario S;
3. the case (B with S, solved through ``solve_case``) must equal H, B with the same values written
   on its entries by hand and solved as a base project, bit for bit: (a) the same outcome (both
   solved, both refused by validation, both refused with the same topology issues, by code and
   element ids, or both another error); (b) for solved ones, the solved states' JSON identical
   with ``timestamp`` left out, and with the case's scenario text removed from its trace (the
   first methods section, titled "Scenario", and each element note that starts with the
   scenario's own opening), so that the rest of the trace (every input, data source, equation
   and note) is H's; (c) the scenario record: every change ``applied``, its value as drawn and
   its base value as B holds it; (d) every element that refers to a changed entry carries the
   scenario's note, and no other element does.

With ``--goal-seek-stride K`` (default 10; 0: none), every K-th project of the selection that has
a spec used by a pipe, and whose base converged, also runs one goal seek: the bore of the spec
of the first lifted pipe, bounds 0.8 to 1.25 times its bore, goal the flow of that pipe's
connection at 1.03 times B's (skipped where B's flow is within 10⁻⁶ m³/s of 0). Then (e) the
request is accepted (200: no 400 or 404 for a valid entry variable); (f) the value found lies in
the bounds; (g) a met result's residual is within its tolerance; (h) the reported override,
applied as a scenario and solved, gives the goal seek's reported state bit for bit (its JSON with
``timestamp`` and ``trace`` left out, D16's apply rule); (i) every element that refers to the spec
carries one goal-seek note, its first, and no other element does (D16: a note on each varied
element).

Solves run without system curves. The report counts, per profile, the projects, those checked
and those with nothing lifted, the changes drawn by kind, the outcomes alike in the case and H
(converged, not converged, invalid, topology error, other error), the goal seeks run, met and
skipped, and the projects with differences, each listed. Exit status 1 on any difference.
``test_library_scenario_check_smoke.py`` runs a selection through the same checks.
"""

import argparse
import copy
import json
import sys
import zlib
from collections import Counter, defaultdict
from multiprocessing import Pool
from typing import Any

from pydantic import ValidationError

from opensolve_pipe.models.api import GoalSeekRequest
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.scenarios import MAX_OVERRIDES
from opensolve_pipe.services.goal_seek import goal_seek_case
from opensolve_pipe.services.scenarios import (
    ScenarioOverrideError,
    ScenarioTopologyError,
    solve_case,
)
from opensolve_pipe.services.solver import TopologyError, solve_project
from tests.differential.corpus import Item, items, load
from tests.differential.equipment_check import NO_CURVES, PROFILES, _dump, profile
from tests.differential.library_check import lifted

SCENARIO_ID = "LIBSCN"
"""The drawn scenario's id (a test input)."""
SCENARIO_NAME = "Library entries changed"
"""The drawn scenario's name (a test input)."""
BORE_FACTORS = (0.93, 1.07)
"""(2) A spec's bore times one of these, by the draw."""
ROUGHNESS_FACTOR = 1.6
"""(2) A custom spec's roughness times this."""
VALUE_FACTORS = (1.3, 0.75)
"""(2) An entry's value times one of these, by the draw."""
REPLACED = {"K": ("Cv", 120.0), "Kv": ("Cv", 120.0), "Cv": ("Kv", 90.0)}
"""(2) A whole coefficient drawn in place of an entry's, by the entry's kind: kind, value (test
inputs of an ordinary size)."""
GOAL_BORE_BOUNDS = (0.8, 1.25)
"""(goal seek) The spec's bore bounds, as factors of its bore."""
GOAL_FLOW_FACTOR = 1.03
"""(goal seek) The goal's target, as a factor of B's flow."""
GOAL_FLOW_FLOOR = 1.0e-6
"""m³/s: a connection whose flow is within this of 0 is no goal (D16's flow floor)."""


def _seed(name: str) -> int:
    return zlib.crc32(name.encode())


def draws(base: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """The entry changes drawn for project ``name`` on its lifted base ``base`` (module docstring,
    step 2), in list order: specs first, then entries."""
    seed = _seed(name)
    out: list[dict[str, Any]] = []
    for i, spec in enumerate(base.get("pipeLibrary", [])):
        bore = BORE_FACTORS[(seed + i) % 2] * float(spec["innerDiameter"])
        out.append(
            {"kind": "pipeSpec", "specId": spec["id"], "field": "innerDiameter", "value": bore}
        )
        if spec["materialId"] == "custom":
            rough = ROUGHNESS_FACTOR * float(spec["roughness"])
            out.append(
                {"kind": "pipeSpec", "specId": spec["id"], "field": "roughness", "value": rough}
            )
        elif spec.get("roughness") is not None and (seed + i) % 3 == 0:
            out.append(
                {"kind": "pipeSpec", "specId": spec["id"], "field": "roughness", "value": None}
            )
    for i, entry in enumerate(base.get("resistanceLibrary", [])):
        if (seed + i) % 4 == 0:
            kind, value = REPLACED[entry["kind"]]
            out.append(
                {
                    "kind": "resistanceEntry",
                    "resistanceId": entry["id"],
                    "field": "coefficient",
                    "value": {"kind": kind, "value": value},
                }
            )
        else:
            value = VALUE_FACTORS[(seed + i) % 2] * float(entry["value"])
            out.append(
                {
                    "kind": "resistanceEntry",
                    "resistanceId": entry["id"],
                    "field": "value",
                    "value": value,
                }
            )
    return out[:MAX_OVERRIDES]


def by_hand(base: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    """``base`` with each change written on its entry as a user would edit it (module
    docstring, H): a value at its field, a null roughness removed, a whole coefficient in place
    of the entry's kind, value and reference diameter. Written here from the contract, not with
    the API's patcher."""
    data = copy.deepcopy(base)
    for change in changes:
        if change["kind"] == "pipeSpec":
            entry = next(e for e in data["pipeLibrary"] if e["id"] == change["specId"])
        else:
            entry = next(e for e in data["resistanceLibrary"] if e["id"] == change["resistanceId"])
        if change["field"] == "coefficient":
            for key in ("kind", "value", "referenceDiameter"):
                entry.pop(key, None)
            entry.update(change["value"])
        elif change["value"] is None:
            entry.pop(change["field"], None)
        else:
            entry[change["field"]] = change["value"]
    return data


def users(base: dict[str, Any], change: dict[str, Any]) -> set[str]:
    """The ids of the components and connections of ``base`` that refer to the entry ``change``
    changes (written here from the contract: pipes by specId, valves by a library resistance,
    fittings by resistanceId)."""
    found: set[str] = set()
    if change["kind"] == "pipeSpec":
        for c in base["connections"]:
            if any(p.get("specId") == change["specId"] for p in c["piping"]["pipes"]):
                found.add(c["id"])
        return found
    eid = change["resistanceId"]
    for comp in base["components"]:
        r = comp.get("resistance")
        if isinstance(r, dict) and r.get("kind") == "library" and r.get("id") == eid:
            found.add(comp["id"])
    for c in base["connections"]:
        if any(f.get("resistanceId") == eid for f in c["piping"].get("fittings", [])):
            found.add(c["id"])
    return found


def _outcome(fn: Any) -> tuple[str, Any]:
    """('state', JSON), ('invalid', None), ('topology', sorted issue keys) or ('error', text)."""
    try:
        return "state", fn()
    except (ValidationError, ScenarioOverrideError):
        return "invalid", None
    except (TopologyError, ScenarioTopologyError) as exc:
        keys = sorted((i.code, tuple(i.component_ids), tuple(i.connection_ids)) for i in exc.issues)
        return "topology", keys
    except Exception as exc:
        return "error", type(exc).__name__


OPENING = f"Scenario '{SCENARIO_NAME}' (id {SCENARIO_ID}) overrides the base project here:"
"""How the case's scenario note on an element opens (D15's note)."""
GOAL_OPENING = "Goal seek set "
"""How a goal seek's note on an element opens (D16's note)."""


def without_scenario(state: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    """The case's state with its scenario text removed (module docstring, (b)), and the elements
    whose trace carried the scenario's note."""
    out = copy.deepcopy(state)
    out.pop("timestamp", None)
    noted: set[str] = set()
    trace = out.get("trace") or {}
    sections = trace.get("methods", {}).get("sections", [])
    if sections and sections[0].get("title") == "Scenario":
        sections.pop(0)
    for eid, element in (trace.get("elements") or {}).items():
        notes = element.get("notes", [])
        if notes and notes[0].startswith(OPENING):
            notes.pop(0)
            noted.add(eid)
    return out, noted


def scenario_problems(
    base: dict[str, Any], changes: list[dict[str, Any]], records: list[dict[str, Any]]
) -> list[str]:
    """(c): every change applied, its value as drawn, its base value as ``base`` holds it."""
    problems: list[str] = []
    if len(records) != len(changes):
        return [f"(c) {len(records)} records for {len(changes)} changes"]
    for change, record in zip(changes, records, strict=True):
        where = f"(c) change {record['index']}"
        if record["state"] != "applied":
            problems.append(f"{where}: {record['state']} ({record['message']})")
            continue
        if change["kind"] == "pipeSpec":
            entry = next(e for e in base["pipeLibrary"] if e["id"] == change["specId"])
        else:
            entry = next(e for e in base["resistanceLibrary"] if e["id"] == change["resistanceId"])
        if change["field"] == "coefficient":
            want_base = {k: entry[k] for k in ("kind", "value", "referenceDiameter") if k in entry}
            want_value = change["value"]
        else:
            want_base = entry.get(change["field"])
            want_value = change["value"]
        if record["value"] != want_value:
            problems.append(f"{where}: value {record['value']!r}, drawn {want_value!r}")
        if record["baseValue"] != want_base:
            problems.append(f"{where}: baseValue {record['baseValue']!r}, base {want_base!r}")
    return problems


def _first_spec_pipe(base: dict[str, Any]) -> tuple[str, str] | None:
    for c in base["connections"]:
        for p in c["piping"]["pipes"]:
            if p.get("specId"):
                return c["id"], p["specId"]
    return None


def goal_note_problems(
    base: dict[str, Any], variable: dict[str, Any], state: dict[str, Any]
) -> list[str]:
    """(i): the elements whose first note, and no other, is the goal seek's are the entry's
    users."""
    elements = (state.get("trace") or {}).get("elements") or {}
    noted: set[str] = set()
    problems: list[str] = []
    for eid, element in elements.items():
        at = [k for k, n in enumerate(element.get("notes", [])) if n.startswith(GOAL_OPENING)]
        if at:
            noted.add(eid)
            if at != [0]:
                problems.append(f"(i) {eid}: goal-seek notes at {at}")
    expected = users(base, variable) & set(elements)
    if noted != expected:
        problems.append(f"(i) goal-seek notes on {sorted(noted)}, users {sorted(expected)}")
    return problems


def goal_seek_problems(base: dict[str, Any], state: dict[str, Any]) -> tuple[str, list[str]]:
    """(e) to (i) for one goal seek on B (module docstring); ('skipped', []) where B has no spec
    pipe or its flow there is about 0."""
    found = _first_spec_pipe(base)
    if found is None:
        return "skipped", []
    cid, spec_id = found
    flow = state["linkResults"].get(cid, {}).get("flow")
    if not isinstance(flow, int | float) or abs(flow) <= GOAL_FLOW_FLOOR:
        return "skipped", []
    spec = next(e for e in base["pipeLibrary"] if e["id"] == spec_id)
    bore = float(spec["innerDiameter"])
    lower, upper = (f * bore for f in GOAL_BORE_BOUNDS)
    request = {
        "project": base,
        "variables": [
            {
                "kind": "pipeSpec",
                "specId": spec_id,
                "field": "innerDiameter",
                "lower": lower,
                "upper": min(upper, 10.0),
            }
        ],
        "goals": [{"quantity": "link_flow", "elementId": cid, "target": GOAL_FLOW_FACTOR * flow}],
    }
    try:
        outcome = goal_seek_case(GoalSeekRequest.model_validate(request))
    except Exception as exc:  # (e): a valid entry variable is never refused
        return "run", [f"(e) goal seek refused: {type(exc).__name__}: {exc}"]
    result = outcome.result
    problems: list[str] = []
    variable = result.variables[0]
    if variable.value is not None and not lower <= variable.value <= min(upper, 10.0):
        problems.append(f"(f) value {variable.value!r} outside [{lower!r}, {upper!r}]")
    goal = result.goals[0]
    if result.met and (goal.residual is None or abs(goal.residual) > goal.tolerance):
        problems.append(f"(g) met with residual {goal.residual!r} > {goal.tolerance!r}")
    if variable.override is not None and outcome.state is not None:
        replay = copy.deepcopy(base)
        replay["scenarios"] = [
            {
                "id": "GS",
                "name": "Goal seek",
                "overrides": [variable.override.model_dump(mode="json", by_alias=True)],
            }
        ]
        kind, solved = _outcome(
            lambda: _dump(solve_case(Project.model_validate(replay), NO_CURVES, "GS")[0])
        )
        if kind != "state":
            problems.append(f"(h) the override replayed: {kind}")
        else:
            reported = _dump(outcome.state)
            for side in (solved, reported):
                side.pop("timestamp", None)
                side.pop("trace", None)
            if json.dumps(solved, sort_keys=True) != json.dumps(reported, sort_keys=True):
                problems.append("(h) the override replayed does not give the reported state")
    if outcome.state is not None:
        problems += goal_note_problems(base, request["variables"][0], _dump(outcome.state))
    return ("met" if result.met else "run"), problems


def check(name: str, project: Project, goal_seek: bool = False) -> dict[str, Any]:
    """The record of one project (module docstring)."""
    record: dict[str, Any] = {
        "name": name,
        "profile": profile(name),
        "outcome": "",
        "counts": {},
        "differences": [],
        "goalSeek": "",
    }
    plain = project.model_copy(update={"scenarios": []})
    kind_a, a = _outcome(lambda: _dump(solve_project(plain, NO_CURVES)))
    lift = lifted(plain, a if kind_a == "state" else None, "exact")
    base = lift.data
    base.pop("scenarios", None)
    changes = draws(base, name)
    if not changes:
        record["outcome"] = "none_lifted"
        return record
    counts: Counter[str] = Counter(f"{c['kind']}.{c['field']}" for c in changes)
    counts.update("null_roughness" for c in changes if c["value"] is None)
    record["counts"] = dict(counts)
    with_scenario = copy.deepcopy(base)
    with_scenario["scenarios"] = [{"id": SCENARIO_ID, "name": SCENARIO_NAME, "overrides": changes}]
    hand = by_hand(base, changes)
    case_kind, case = _outcome(
        lambda: solve_case(Project.model_validate(with_scenario), NO_CURVES, SCENARIO_ID)
    )
    hand_kind, hand_state = _outcome(
        lambda: _dump(solve_project(Project.model_validate(hand), NO_CURVES))
    )
    problems: list[str] = []
    if case_kind != hand_kind:
        problems.append(f"(a) the case: {case_kind}, by hand: {hand_kind}")
    elif case_kind == "state":
        state, scenario = case
        dumped, noted = without_scenario(_dump(state))
        hand_state.pop("timestamp", None)
        if json.dumps(dumped, sort_keys=True) != json.dumps(hand_state, sort_keys=True):
            problems.append("(b) the case's state is not the hand-edited project's")
        records = scenario.model_dump(mode="json", by_alias=True)["overrides"]
        problems += scenario_problems(base, changes, records)
        expected = set().union(*(users(base, c) for c in changes))
        elements = set((dumped.get("trace") or {}).get("elements") or {})
        if noted != expected & elements:
            problems.append(f"(d) notes on {sorted(noted)}, users {sorted(expected & elements)}")
        record["outcome"] = "converged" if state.converged else "not_converged"
    elif case != hand_state:
        problems.append(f"(a) the case: {case!r}, by hand: {hand_state!r}")
    else:
        record["outcome"] = case_kind
    if goal_seek and kind_a == "state" and a["converged"]:
        status, gs_problems = goal_seek_problems(base, a)
        record["goalSeek"] = status
        problems += gs_problems
    record["differences"] = problems
    return record


def run(work: tuple[bool, Item]) -> dict[str, Any]:
    goal_seek, (name, spec) = work
    try:
        project = load(spec)
    except Exception as ex:
        return {
            "name": name,
            "profile": profile(name),
            "outcome": "load_error",
            "counts": {},
            "differences": [],
            "goalSeek": "",
            "error": repr(ex),
        }
    try:
        return check(name, project, goal_seek)
    except Exception as ex:
        return {
            "name": name,
            "profile": profile(name),
            "outcome": "crash",
            "counts": {},
            "differences": [f"crash: {ex!r}"],
            "goalSeek": "",
        }


def check_all(selection: list[Item], workers: int = 1, stride: int = 0) -> list[dict[str, Any]]:
    """The records of ``selection``, in order; every ``stride``-th also runs a goal seek."""
    work = [(stride > 0 and i % stride == 0, item) for i, item in enumerate(selection)]
    if workers <= 1:
        return [run(w) for w in work]
    with Pool(workers) as pool:
        return pool.map(run, work, chunksize=4)


def summarize(records: list[dict[str, Any]]) -> list[str]:
    by: dict[str, Counter[str]] = defaultdict(Counter)
    for r in records:
        for key in (r["profile"], "all"):
            c = by[key]
            c["projects"] += 1
            c[r["outcome"] or "?"] += 1
            if r["outcome"] not in ("none_lifted", "load_error", "crash"):
                c["checked"] += 1
            c.update(r["counts"])
            if r["goalSeek"]:
                c[f"goal_seek_{r['goalSeek']}"] += 1
            if r["differences"]:
                c["different"] += 1
    lines = []
    for key in (*PROFILES, "all"):
        if key in by:
            lines.append(f"{key}: " + ", ".join(f"{k} {v}" for k, v in sorted(by[key].items())))
    for r in records:
        for d in r["differences"]:
            lines.append(f"DIFFERENT {r['name']}: {d}")
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--only", default="")
    parser.add_argument("--goal-seek-stride", type=int, default=10)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    selection = [i for i in items() if i[0].startswith(args.only)]
    records = check_all(selection, args.workers, args.goal_seek_stride)
    for line in summarize(records):
        print(line)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=1)
    sys.exit(1 if any(r["differences"] for r in records) else 0)


if __name__ == "__main__":
    main()
