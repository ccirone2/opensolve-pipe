"""Project library entries as scenario targets and goal-seek variables, through the public API,
tested independently of their implementation (CLAUDE.md D6, D15, D16, D22; the library scenario
slice, whose contract is ``models/scenarios.py``'s ``PipeSpecOverride`` and
``ResistanceEntryOverride`` and ``models/goal_seek.py``'s ``PipeSpecVariable`` and
``ResistanceEntryVariable``).

Written from the decisions, the proposals (scenario-manager.md, goal-seek.md, project-library.md
§5, §9.4) and the models by a tester who did not read ``services/``. A scenario's library
override is written here by the independent patcher (``scenario_patch.by_hand``), which writes the
value on the entry in ``pipeLibrary`` or ``resistanceLibrary``; expected flows are closed forms
(``derivations_project_library``'s Darcy-Weisbach + Colebrook, the ISA definition of Cv and Kv,
K₀ (D/d₀)⁴) solved here with brentq, never by solver code.

1. **Metamorphic (the slice's main proof).** Each entry change (a spec's bore; its roughness, a
   number or null on a library-material spec, the material's Farshad roughness at the spec's
   bore; a resistance entry's value; its whole coefficient, K to Cv, Kv to K and Cv to K) on the
   coefficient-entries line, the reverse-flow reducer line, an NPS 60 carbon-steel line and the
   web's condenser water example, alone and together with other overrides, solves through
   ``POST /api/v1/solve`` with ``scenarioId`` as the base project with that entry edited by hand,
   bit for bit, apart from the scenario's record and text. The record gives each override's
   state, value, base value and unit ('m' for a bore and a roughness, '' for a value and a
   coefficient); every element that uses a changed entry (pipes by specId, valves by
   ``{kind: 'library', id}``, fittings by resistanceId) gets the scenario's note naming the entry,
   and the methods "Scenario" section names each change. Each single change moves the solution
   beyond D6, so a value that never reached the solver fails.
2. **Closed forms.** One spec pipe between two reservoirs whose bore a scenario changes: the flow
   is Darcy-Weisbach + Colebrook solved exactly for v on the new bore (a custom spec's roughness,
   or carbon steel's Farshad roughness at the new bore), within D6 and 10⁻⁶. A K entry stated at
   d₀ ≠ D whose value, or whole coefficient, a scenario changes: the valve's loss is
   K₀' (Q/A₀')²/2g (a Cv: its definition), its K on the valve's bore K₀' (D/d₀')⁴.
3. **Goal seek** on a spec's bore (custom and Farshad roughness), on a spec's roughness (no
   roughness in the base: the search starts at Farshad's at the bore), on a Cv entry used by two
   valves (both take each value: equal K), and on a K entry in a scenario that sets the entry's
   whole coefficient (the reported override is a coefficient override holding the value found
   and its bore): the goal met, the closed-form law at the value found within the tolerance plus
   D6 of the target and, at the smallest tolerance, the value within D6 of the brentq inverse;
   the reported override, applied as a scenario and solved, and written by hand and solved, gives
   the reported state bit for bit; the methods text writes an entry's value with its kind.
4. **Errors.** An entry the project lacks is orphaned, reported naming it and ignored, whatever
   its value; an invalid value is 400 at its override (``...overrides.N`` or below its value,
   with the hand-edited project's errors), never quoting the value; a coefficient with another
   key is 400 ``invalid_coefficient`` at ``...overrides.N.value``; a value and a coefficient on
   one entry is 400 at the scenario; names, sources, materials, display fields and a K's bore are
   not targets. A roughness variable's lower bound must be above 0; a bound outside the field's
   own, or one at which the network refuses (an orifice plate's β ≥ 1), is 400 at it by index; an
   entry no element uses is 400 VARIABLE_NOT_APPLICABLE; an unknown entry 404 UNKNOWN_PIPE_SPEC /
   UNKNOWN_RESISTANCE. A bore that makes an orifice plate's β ≥ 1 in a scenario is the
   hand-edited project's 422, its message naming the scenario by id.
"""

import copy
import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, get_args

import httpx
import pytest
from fastapi.testclient import TestClient
from scipy.optimize import brentq

from opensolve_pipe.main import app
from opensolve_pipe.models import goal_seek as goal_models
from opensolve_pipe.models import scenarios as scenario_models
from tests.fixtures.condenser_charts import committed_project
from tests.reference import derivations as dv
from tests.reference import derivations_goal_seek as dg
from tests.reference import derivations_project_library as dl
from tests.reference import element_laws as el
from tests.reference.case_format import (
    case_path,
    isolation_valve,
    read_case,
    reservoir,
)
from tests.reference.scenario_patch import (
    LIBRARY_LISTS,
    PIPE_SPEC_FIELDS,
    RESISTANCE_ENTRY_FIELDS,
    HandApplied,
    by_hand,
    expected_records,
    library_note_elements,
    note_elements,
    same_json,
    without_scenarios,
)
from tests.reference.test_project_library import differences, within_d6, without_annotation

SOLVE = "/api/v1/solve"
GOAL_SEEK = "/api/v1/goal-seek"
PLAIN = {"includeSystemCurve": False}
RELATIVE = 0.005  # D6
FLOW_FLOOR = 1.0e-9  # m³/s
HEAD_FLOOR = 0.01  # m
TIGHT = 1.0e-6
"""Relative agreement of a closed-form flow where D6 cannot tell a wrong value apart (Farshad's
roughness at the base bore instead of the scenario's moves this case's flow 2×10⁻⁴); the solver
stops at 10⁻⁷ m of energy residual (D7), about 3×10⁻⁸ of these lines' heads."""
ROUND_OFF = 1.0e-14
"""Relative agreement of two evaluations of one formula grouped differently."""
CONVERSION = 1.0e-12
"""Relative agreement of a valve's K with fluids' ``Cv_to_K`` (TSD §5.3's conversion)."""
ENERGY_STOP_ABSOLUTE = 1.0e-7
ENERGY_STOP_ROUND_OFF = 4.0 * 2.0**-52
"""The energy stop test (CLAUDE.md D7): 10⁻⁷ m + 4ε·max(|H|)."""
SCENARIO_SECTION = "Scenario"
SENTINEL = "SENTINEL-4b7a"
SENTINEL_DIGITS = "1234567"
"""Text and digits that must never come back in an error (D10, SDD §5.1.2)."""


# --------------------------------------------------------------------------- the API

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own, changed every 40 requests: the
    rate limit (60 a minute per client) is never reached, and no bucket is shared with the rest
    of the suite."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.83.{n // 256 % 256}.{n % 256}", 50000))

    def post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        if self._sent == 40:
            self._client, self._sent = self._new(), 0
        self._sent += 1
        response: httpx.Response = self._client.post(path, json=body)
        return response

    def solve(self, project: dict[str, Any], scenario_id: str | None = None) -> httpx.Response:
        body: dict[str, Any] = {"project": project, "options": PLAIN}
        if scenario_id is not None:
            body["scenarioId"] = scenario_id
        return self.post(SOLVE, body)

    def solved(self, project: dict[str, Any], scenario_id: str | None = None) -> dict[str, Any]:
        """The solvedState of a solve that must succeed."""
        response = self.solve(project, scenario_id)
        assert response.status_code == 200, f"{response.status_code} {response.text[:2000]}"
        state: dict[str, Any] = response.json()["solvedState"]
        return state


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


# --------------------------------------------------------------------------- building scenarios


def spec_override(spec_id: str, name: str, value: Any) -> dict[str, Any]:
    return {"kind": "pipeSpec", "specId": spec_id, "field": name, "value": value}


def entry_override(resistance_id: str, name: str, value: Any) -> dict[str, Any]:
    return {"kind": "resistanceEntry", "resistanceId": resistance_id, "field": name, "value": value}


def scenario(sid: str, name: str, overrides: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": sid, "name": name, "overrides": overrides}


def with_scenarios(project: dict[str, Any], *scenarios: dict[str, Any]) -> dict[str, Any]:
    return {**copy.deepcopy(project), "scenarios": [copy.deepcopy(s) for s in scenarios]}


# --------------------------------------------------------------------------- networks


def coefficients() -> dict[str, Any]:
    """``coefficient_entries``: custom specs PSA and PSB; RSCV (Cv 900) on V1, V2 and L2's first
    fitting; RSKV (Kv 700) on CV1 and L2's gate valve fittings; RSK (K 0.8 at 0.1023 m) on PRV1
    and L2's third fitting; RSUNUSED used by nothing."""
    return dl.coefficient_entries().project


def reverse_reducers() -> dict[str, Any]:
    """``reverse_reducer_line``: K, Cv and Kv entries on two reducers, a custom fitting and a
    valve of two bores, in reverse flow."""
    return dl.reverse_reducer_line().project


def nps60() -> dict[str, Any]:
    """``nps60_line``: one 400 m pipe on the NPS 60 carbon-steel spec PS60, no roughness given
    (Farshad's at its bore)."""
    return dl.nps60_line().project


def nps60_rough() -> dict[str, Any]:
    """``nps60_line`` with PS60's roughness given, 10⁻⁴ m, so that a null override takes it back
    to Farshad's at the bore."""
    project = nps60()
    project["pipeLibrary"][0]["roughness"] = 1.0e-4
    return project


def condenser() -> dict[str, Any]:
    """The web's condenser water example (``condenserWaterExample()``, as the committed chart
    fixture holds it): PS1, an NPS 60 carbon-steel spec with no roughness on 25 pipes, and RS1, a
    Cv 48,800 entry on the six cell valves and the six pump suction lines' fittings; its own
    scenario S1 ("Winter") is left out, and its overrides reused in ``CONDENSER_COMBINED``."""
    return without_scenarios(committed_project())


def _winter_overrides() -> list[dict[str, Any]]:
    overrides: list[dict[str, Any]] = committed_project()["scenarios"][0]["overrides"]
    return overrides


NETWORKS: dict[str, Callable[[], dict[str, Any]]] = {
    "coefficients": coefficients,
    "reverse_reducers": reverse_reducers,
    "nps60": nps60,
    "nps60_rough": nps60_rough,
    "condenser": condenser,
}


@dataclass(frozen=True)
class EntryCase:
    """A scenario on a network, and whether it must move the solution beyond D6."""

    network: str
    scenario: dict[str, Any]
    moves: bool = True


def _case(network: str, name: str, *overrides: dict[str, Any], moves: bool = True) -> EntryCase:
    return EntryCase(network, scenario("S1", name, list(overrides)), moves)


ENTRY_CASES: dict[str, EntryCase] = {
    "coefficients_bore": _case(
        "coefficients", "PSA bore", spec_override("PSA", "innerDiameter", 0.14)
    ),
    "coefficients_roughness": _case(
        "coefficients", "PSB roughness", spec_override("PSB", "roughness", 2.0e-4)
    ),
    "coefficients_cv_value": _case(
        "coefficients", "RSCV Cv 600", entry_override("RSCV", "value", 600.0)
    ),
    "coefficients_k_value": _case("coefficients", "RSK K 2", entry_override("RSK", "value", 2.0)),
    "coefficients_kv_value": _case(
        "coefficients", "RSKV Kv 350", entry_override("RSKV", "value", 350.0)
    ),
    "coefficients_k_to_cv": _case(
        "coefficients",
        "RSK to Cv 150",
        entry_override("RSK", "coefficient", {"kind": "Cv", "value": 150.0}),
    ),
    "coefficients_kv_to_k": _case(
        "coefficients",
        "RSKV to K 3 at 0.12 m",
        entry_override(
            "RSKV", "coefficient", {"kind": "K", "value": 3.0, "referenceDiameter": 0.12}
        ),
    ),
    "coefficients_unused_entry": _case(
        "coefficients", "An unused entry", entry_override("RSUNUSED", "value", 10.0), moves=False
    ),
    "coefficients_combined": _case(
        "coefficients",
        "Every entry at once",
        spec_override("PSA", "innerDiameter", 0.14),
        spec_override("PSB", "roughness", 2.0e-4),
        entry_override("RSCV", "value", 600.0),
        entry_override("RSK", "coefficient", {"kind": "Cv", "value": 150.0}),
        entry_override("RSKV", "value", 500.0),
        {"kind": "component", "componentId": "R1", "field": "liquidLevel", "value": 27.0},
        spec_override("PSGONE", "innerDiameter", 0.1),
        entry_override("RSGONE", "value", 5.0),
    ),
    "reverse_k_to_cv": _case(
        "reverse_reducers",
        "RSR to Cv 200",
        entry_override("RSR", "coefficient", {"kind": "Cv", "value": 200.0}),
    ),
    "reverse_cv_value": _case(
        "reverse_reducers", "RSRC Cv 600", entry_override("RSRC", "value", 600.0)
    ),
    "reverse_bore": _case(
        "reverse_reducers", "PSB bore", spec_override("PSB", "innerDiameter", 0.12)
    ),
    "nps60_bore": _case("nps60", "PS60 bore", spec_override("PS60", "innerDiameter", 1.4)),
    "nps60_roughness": _case("nps60", "PS60 roughness", spec_override("PS60", "roughness", 2.0e-4)),
    "nps60_roughness_null": _case(
        "nps60_rough", "PS60 to Farshad", spec_override("PS60", "roughness", None)
    ),
    "condenser_bore": _case(
        "condenser", "Headers at 1.40 m", spec_override("PS1", "innerDiameter", 1.40)
    ),
    "condenser_roughness": _case(
        "condenser", "Old headers", spec_override("PS1", "roughness", 5.0e-4)
    ),
    "condenser_cv_value": _case(
        "condenser", "Cell valves Cv 20000", entry_override("RS1", "value", 20000.0)
    ),
    "condenser_cv_to_k": _case(
        "condenser",
        "Cell valves K 2 at 0.74294 m",
        entry_override(
            "RS1", "coefficient", {"kind": "K", "value": 2.0, "referenceDiameter": 0.74294}
        ),
    ),
}
"""Each entry change alone (test inputs), each moving the solution beyond D6 but the unused
entry's, and two with other overrides: one of every entry of the coefficient line, a reservoir
level and two orphaned overrides; and the condenser example's winter case (below) with its
headers and cell valves changed."""
ENTRY_CASES["condenser_combined"] = EntryCase(
    "condenser",
    scenario(
        "S1",
        "Winter, headers at 1.45 m, cell valves Cv 30000",
        [
            *_winter_overrides(),
            spec_override("PS1", "innerDiameter", 1.45),
            entry_override("RS1", "value", 30000.0),
        ],
    ),
)


# --------------------------------------------------------------------------- comparing


def comparable(body: dict[str, Any]) -> dict[str, Any]:
    """A response without what may differ between two solves of one project: computeTime, the
    timestamp and the scenario record (checked on its own)."""
    out = {k: v for k, v in body.items() if k not in ("computeTime", "scenario")}
    if "solvedState" in out:
        out["solvedState"] = {k: v for k, v in out["solvedState"].items() if k != "timestamp"}
    return out


def target_id(override: dict[str, Any]) -> str:
    """The id an override names: its component, connection or library entry."""
    found: str = next(
        override[key]
        for key in ("componentId", "connectionId", "specId", "resistanceId")
        if key in override
    )
    return found


def record_problems(
    record: dict[str, Any] | None, sc: dict[str, Any], hand: HandApplied
) -> list[str]:
    """The response's scenario record against the patcher's: each override's state, value, base
    value, unit ('m' for a bore and a roughness, '' for a value and a coefficient) and message
    (none when applied; one naming the missing entry when orphaned)."""
    sid = sc["id"]
    if record is None:
        return [f"{sid}: the response's scenario is null"]
    expected = expected_records(hand)
    if record["id"] != sid or len(record["overrides"]) != len(expected):
        return [f"{sid}: record {record['id']} with {len(record['overrides'])} overrides"]
    problems = []
    for got, want in zip(record["overrides"], expected, strict=True):
        at = f"{sid} override {want['index']}"
        if got["index"] != want["index"] or not same_json(got["override"], want["override"]):
            problems.append(f"{at}: recorded as {got['index']} {got['override']}")
        if got["state"] != want["state"]:
            problems.append(f"{at}: state {got['state']}, expected {want['state']}")
            continue
        if want["state"] == "applied":
            for key in ("value", "baseValue"):
                if not same_json(got[key], want[key]):
                    problems.append(f"{at}: {key} {got[key]!r}, expected {want[key]!r}")
            if want["unit"] is not None and got["unit"] != want["unit"]:
                problems.append(f"{at}: unit {got['unit']!r}, expected {want['unit']!r}")
            if got["message"]:
                problems.append(f"{at}: applied, with the message {got['message']!r}")
        else:
            if got["value"] is not None or got["baseValue"] is not None:
                problems.append(f"{at}: {got['state']} with a value or base value")
            if target_id(want["override"]) not in got["message"]:
                problems.append(f"{at}: message {got['message']!r} does not name its target")
    return problems


def note_start(sc: dict[str, Any]) -> str:
    return f"Scenario '{sc['name']}' (id {sc['id']}) overrides the base project here:"


def without_scenario_text(
    state: dict[str, Any], sc: dict[str, Any], hand: HandApplied
) -> tuple[dict[str, Any], list[str]]:
    """The solved state without the scenario's own text, and what is wrong with that text: a
    first methods section titled "Scenario" that opens with the scenario, gives one "(base: "
    item per applied override, each library one naming its entry, and one "Not applied
    (orphaned)" item per orphaned override; the first note of each element an applied override
    targets or that uses a changed entry, starting "Scenario '<name>' (id <id>) overrides the
    base project here:" and naming each changed entry it uses; no such note elsewhere."""
    sid = sc["id"]
    state = copy.deepcopy(state)
    sections = state["trace"]["methods"]["sections"]
    if not sections or sections[0]["title"] != SCENARIO_SECTION:
        return state, [f"{sid}: no first methods section titled {SCENARIO_SECTION!r}"]
    items = sections.pop(0)["items"]
    problems = []
    if not items or f"(id {sid})" not in items[0] or sc["name"] not in items[0]:
        problems.append(f"{sid}: the Scenario section does not open with the scenario: {items}")
    changes = [item for item in items if "(base: " in item]
    if len(changes) != len(hand.applied()):
        problems.append(f"{sid}: {len(changes)} applied items, expected {len(hand.applied())}")
    for o in hand.applied():
        if o.override["kind"] in LIBRARY_LISTS:
            entry = target_id(o.override)
            if not any(f"({entry})" in item for item in changes):
                problems.append(f"{sid}: no Scenario item names the change of {entry}: {items}")
    orphaned = sum(item.startswith("Not applied (orphaned)") for item in items)
    if orphaned != hand.count("orphaned"):
        problems.append(f"{sid}: {orphaned} orphaned items, expected {hand.count('orphaned')}")
    direct = note_elements(hand)
    library = library_note_elements(hand)
    start = note_start(sc)
    for element, trace in state["trace"]["elements"].items():
        notes = trace["notes"]
        expected = element in direct or element in library
        if not expected:
            if any(n.startswith(f"Scenario '{sc['name']}'") for n in notes):
                problems.append(f"{sid}: {element} uses no changed value but has the note")
            continue
        if not notes or not notes[0].startswith(start):
            problems.append(
                f"{sid}: the first note of {element} is not the scenario's: {notes[:1]}"
            )
            continue
        note = notes.pop(0)
        for entry in sorted(library.get(element, ())):
            if f"({entry})" not in note:
                problems.append(f"{sid}: {element}'s note does not name {entry}: {note!r}")
        n = direct.get(element, 0)
        if note.count("(base: ") < max(n, 1) or (
            element not in library and note.count("(base: ") != n
        ):
            problems.append(f"{sid}: {element}'s note does not give its override(s): {note!r}")
    return state, problems


def moved(got: dict[str, Any], base: dict[str, Any]) -> bool:
    """Whether a solution differs from the base's beyond D6 somewhere: a connection's flow by
    0.5 % (at least 10⁻⁹ m³/s), or a node's EGL by 0.01 m."""
    for cid, link in base["linkResults"].items():
        other = got["linkResults"].get(cid)
        if other is None or not within_d6(other["flow"], link["flow"], FLOW_FLOOR):
            return True
    for key, node in base["nodeResults"].items():
        other = got["nodeResults"].get(key)
        if other is None or abs(other["egl"] - node["egl"]) > HEAD_FLOOR:
            return True
    return False


# --------------------------------------------------------------------------- 1. metamorphic


@pytest.mark.parametrize("name", list(ENTRY_CASES))
def test_an_entry_change_solves_as_the_entry_edited_by_hand(api: Api, name: str) -> None:
    """The slice's main proof: a scenario's library override solves as the base project with
    that entry edited by hand (``scenario_patch.by_hand`` writes it on the entry), bit for bit,
    apart from the scenario's record and text (module docstring, item 1); a single change moves
    the solution beyond D6."""
    case = ENTRY_CASES[name]
    base = NETWORKS[case.network]()
    project = with_scenarios(base, case.scenario)
    hand = by_hand(project, case.scenario)
    got = api.solve(project, case.scenario["id"])
    want = api.solve(hand.project)
    assert want.status_code == 200, want.text[:2000]
    assert got.status_code == 200, got.text[:2000]
    body = got.json()
    problems = record_problems(body["scenario"], case.scenario, hand)
    state, text_problems = without_scenario_text(body["solvedState"], case.scenario, hand)
    problems += text_problems
    problems += differences(comparable({**body, "solvedState": state}), comparable(want.json()))
    assert not problems, "\n".join(problems)
    base_state = api.solved(base)
    assert moved(body["solvedState"], base_state) == case.moves, name


def test_every_library_field_has_a_metamorphic_case() -> None:
    """Every field of the two override kinds (the models' literals) is changed by some case, and
    a roughness both to a number and to null, a coefficient both to and from a K."""
    used = {
        (o["kind"], o["field"])
        for case in ENTRY_CASES.values()
        for o in case.scenario["overrides"]
        if o["kind"] in LIBRARY_LISTS
    }
    wanted = {("pipeSpec", f) for f in get_args(scenario_models.PipeSpecField)} | {
        ("resistanceEntry", f) for f in get_args(scenario_models.ResistanceEntryField)
    }
    assert wanted <= used, wanted - used
    assert set(get_args(scenario_models.PipeSpecField)) == set(PIPE_SPEC_FIELDS)
    assert set(get_args(scenario_models.ResistanceEntryField)) == set(RESISTANCE_ENTRY_FIELDS)
    roughness = [
        o["value"]
        for c in ENTRY_CASES.values()
        for o in c.scenario["overrides"]
        if o["kind"] == "pipeSpec" and o["field"] == "roughness"
    ]
    assert None in roughness
    assert any(isinstance(r, float) for r in roughness)
    kinds = {
        o["value"]["kind"]
        for c in ENTRY_CASES.values()
        for o in c.scenario["overrides"]
        if o["kind"] == "resistanceEntry" and o["field"] == "coefficient"
    }
    assert {"K", "Cv"} <= kinds


# --------------------------------------------------------------------------- 2. closed forms

LINE_BORES = (0.3, 0.2)
"""m: the line's spec bore in the base and in the scenario (test inputs)."""
LINE_LENGTH = 300.0
LINE_H1, LINE_H2 = (2.0, 10.0), (0.0, 9.0)
"""Reservoir (elevation, level): 3 m of head across the line."""
LINE_HEAD = sum(LINE_H1) - sum(LINE_H2)


def line_spec(bore: float, material: Literal["custom", "carbon_steel"]) -> dl.Spec:
    """PSL: a custom spec with the suite's 45 μm roughness, or a carbon-steel spec with none
    (Farshad's at its bore)."""
    if material == "custom":
        return dl.Spec("PSL", bore, name="Line spec, custom")
    return dl.Spec("PSL", bore, roughness=None, material_id="carbon_steel", name="Line spec, steel")


def line_project(spec: dl.Spec) -> dict[str, Any]:
    """R1 (H 12 m) → L1, 300 m on spec PSL → R2 (H 9 m); no fittings, so the whole head is pipe
    friction (D10: a boundary adds no loss)."""
    fluid, _, _ = dl.liquid_a()
    components = [
        reservoir("R1", *LINE_H1).model_dump(mode="json", exclude_none=True),
        reservoir("R2", *LINE_H2).model_dump(mode="json", exclude_none=True),
    ]
    connections = [dl.connection("L1", "R1:port_1", "R2:port_1", [dl.spec_pipe(spec, LINE_LENGTH)])]
    return dl.project_json(
        "ref-library-scenario-line", "One spec pipe", fluid, components, connections, specs=[spec]
    )


def line_eps(spec: dl.Spec, bore: float) -> float:
    """The roughness of a pipe on ``spec`` with the bore ``bore``: the spec's, or carbon steel's
    Farshad roughness at that bore."""
    if spec.roughness is not None:
        return spec.roughness
    return dl.farshad_carbon_steel(bore)


def line_flow(bore: float, eps: float) -> float:
    """Q = v π D²/4, v from Darcy-Weisbach + Colebrook solved exactly for v given the head
    (``colebrook_velocity``)."""
    _, _, nu = dl.liquid_a()
    q = dl.colebrook_velocity(LINE_HEAD, bore, LINE_LENGTH, eps, nu) * dv.area(bore)
    dl.require_turbulent(nu, [(q, bore)])
    return q


@pytest.mark.parametrize("material", ["custom", "carbon_steel"])
def test_a_bore_change_on_a_spec_pipe_meets_colebrook(
    api: Api, material: Literal["custom", "carbon_steel"]
) -> None:
    """A scenario changes PSL's bore from 0.3 m to 0.2 m: the segment is solved on 0.2 m, with
    the custom spec's roughness or carbon steel's Farshad roughness at 0.2 m (the spec gives
    none), and its flow is Colebrook's on that bore, within D6 and 10⁻⁶ (10⁻⁶ tells Farshad at the
    base bore apart: it would move the flow 2×10⁻⁴)."""
    base_bore, bore = LINE_BORES
    spec = line_spec(base_bore, material)
    sc = scenario("S1", "Smaller line", [spec_override("PSL", "innerDiameter", bore)])
    state = api.solved(with_scenarios(line_project(spec), sc), "S1")
    assert state["converged"], state["convergence"]
    eps = line_eps(spec, bore)
    want = line_flow(bore, eps)
    segment = state["linkResults"]["L1"]["segments"][0]
    assert segment["innerDiameter"] == bore, segment
    assert abs(segment["roughness"] - eps) <= ROUND_OFF * eps, (segment["roughness"], eps)
    q = state["linkResults"]["L1"]["flow"]
    assert within_d6(q, want, FLOW_FLOOR), (q, want)
    assert abs(q - want) <= TIGHT * want, f"flow {q!r}, closed form {want!r}: {q / want - 1:.3e}"
    if material == "carbon_steel":
        other = line_flow(bore, line_eps(spec, base_bore))
        assert abs(other / want - 1.0) > 100.0 * TIGHT, "the tight check cannot tell the bores"


STATED = dl.K30
"""RS30, K₀ 0.30 stated at d₀ 0.7366 m, on ``k_entry_valve``'s 0.74295 m valve."""
K_ENTRY_CHANGES: dict[str, tuple[str, Any, dl.Entry]] = {
    "value": ("value", 0.9, dl.Entry("RS30", "K", 0.9, reference_diameter=0.7366)),
    "k_at_another_bore": (
        "coefficient",
        {"kind": "K", "value": 0.6, "referenceDiameter": 0.70},
        dl.Entry("RS30", "K", 0.6, reference_diameter=0.70),
    ),
    "cv": (
        "coefficient",
        {"kind": "Cv", "value": 30000.0},
        dl.Entry("RS30", "Cv", 30000.0),
    ),
}
"""A scenario's change of RS30 (test inputs) and the entry it makes."""


@pytest.mark.parametrize("change", list(K_ENTRY_CHANGES))
def test_a_k_entry_change_at_its_stated_bore(api: Api, change: str) -> None:
    """``k_entry_valve`` (R1 → 15 m → V1 on RS30 → 15 m → R2, 0.25 m of head) with RS30's value,
    or its whole coefficient, changed by a scenario: the valve's loss is the new entry's,
    K₀' (Q/A₀')²/2g (a Cv: ΔP_ref Q²/(ρ_w g Q_ref²)), at the solved flow to the energy stop
    tolerance; its K on the 0.74295 m bore K₀' (D/d₀')⁴ (a Cv: fluids' Cv_to_K); the flow the
    closed form's within D6 and 10⁻⁶."""
    field_name, value, entry = K_ENTRY_CHANGES[change]
    case = dl.k_entry_valve()
    sc = scenario("S1", f"RS30 {change}", [entry_override("RS30", field_name, value)])
    state = api.solved(with_scenarios(case.project, sc), "S1")
    assert state["converged"], state["convergence"]
    _, _, nu = dl.liquid_a()
    d, eps = dl.SPEC30.inner_diameter, dl.SPEC30.eps

    def head_loss(q: float) -> float:
        return sum(dl.friction_head_loss(q, d, 15.0, eps, nu) for _ in range(2)) + entry.head_loss(
            q
        )

    want = dl.solve_flow(head_loss, 0.25, dl.turbulent_flow(d, nu))
    for cid in ("L1", "L2"):
        q = state["linkResults"][cid]["flow"]
        assert within_d6(q, want, FLOW_FLOOR), (cid, q, want)
        assert abs(q - want) <= TIGHT * want, (cid, q, want, q / want - 1)
    q = state["linkResults"]["L1"]["flow"]
    valve = state["valveResults"]["V1"]
    k = entry.k(d) if entry.kind == "K" else dl.fluids_k(entry.kind, entry.value, d)
    agreement = ROUND_OFF if entry.kind == "K" else CONVERSION
    assert abs(valve["kOpen"] - k) <= agreement * k, (valve["kOpen"], k)
    loss = entry.head_loss(q)
    h_in, h_out = (state["nodeResults"][f"V1:{p}"]["egl"] for p in ("inlet", "outlet"))
    stop = ENERGY_STOP_ABSOLUTE + ENERGY_STOP_ROUND_OFF * max(abs(h_in), abs(h_out))
    assert abs(valve["headLoss"] - loss) <= stop + CONVERSION * loss, (valve["headLoss"], loss)
    assert abs(h_in - h_out - loss) <= stop + CONVERSION * loss, (h_in - h_out, loss)
    assert within_d6(valve["headLoss"], entry.head_loss(want), HEAD_FLOOR)


# --------------------------------------------------------------------------- 3. goal seek

GOAL_LINE_BORE = 0.25
BORE_BOUNDS = (0.1, 0.5)
LINE_TARGET = 0.05
"""m³/s: the line flow sought (a test input)."""
ROUGHNESS_BOUNDS = (1.0e-6, 1.0e-3)
ROUGHNESS_TARGET_FRACTION = 0.95
"""The roughness goal seeks 95 % of the line's flow on Farshad's roughness."""

TV_SPEC = dl.SPEC_G
"""PSG, a custom 0.1023 m spec with 45 μm roughness, on the two-valve line's three pipes."""
TV_ENTRY = dl.CV200
"""RSG, Cv 200, on V1 and V2 (made-up input)."""
TV_LENGTHS = (40.0, 30.0, 30.0)
TV_H1, TV_H2 = (1.0, 12.0), (0.0, 2.0)
TV_HEAD = sum(TV_H1) - sum(TV_H2)
TV_TARGET = 0.02
"""m³/s: the valve flow sought (a test input)."""
CV_BOUNDS = (10.0, 5000.0)
K_BOUNDS = (0.5, 500.0)
SCENARIO_K0, SCENARIO_D0 = 6.0, 0.09
SCENARIO_K: dict[str, Any] = {"kind": "K", "value": SCENARIO_K0, "referenceDiameter": SCENARIO_D0}
"""The scenario's whole coefficient for RSG: K₀ 6 stated at 0.09 m (a test input)."""


def two_valve_project() -> dict[str, Any]:
    """R1 (H 13 m) → L1 [PSG 40 m] → V1 gate on RSG → L2 [PSG 30 m] → V2 gate on RSG
    → L3 [PSG 30 m] → R2 (H 2 m): one entry used by two valves."""
    fluid, _, _ = dl.liquid_a()
    ref = dl.library_ref(TV_ENTRY.id)
    components = [
        reservoir("R1", *TV_H1).model_dump(mode="json", exclude_none=True),
        dl.component_json(isolation_valve("V1", 0.0, "gate"), ref),
        dl.component_json(isolation_valve("V2", 0.0, "gate"), ref),
        reservoir("R2", *TV_H2).model_dump(mode="json", exclude_none=True),
    ]
    ends = [("R1:port_1", "V1:inlet"), ("V1:outlet", "V2:inlet"), ("V2:outlet", "R2:port_1")]
    connections = [
        dl.connection(f"L{i + 1}", a, b, [dl.spec_pipe(TV_SPEC, x)])
        for i, ((a, b), x) in enumerate(zip(ends, TV_LENGTHS, strict=True))
    ]
    return dl.project_json(
        "ref-library-scenario-two-valves",
        "One Cv entry on two valves",
        fluid,
        components,
        connections,
        specs=[TV_SPEC],
        entries=[TV_ENTRY],
    )


def tv_pipes(q: float) -> float:
    _, _, nu = dl.liquid_a()
    d, eps = TV_SPEC.inner_diameter, TV_SPEC.eps
    return sum(dl.friction_head_loss(q, d, x, eps, nu) for x in TV_LENGTHS)


def tv_flow(entry: dl.Entry) -> float:
    """The two-valve line's flow with both valves on ``entry``: H1 − H2 = Σ h_f + 2 h_entry."""
    _, _, nu = dl.liquid_a()
    q = dl.solve_flow(
        lambda q: tv_pipes(q) + 2.0 * entry.head_loss(q),
        TV_HEAD,
        dl.turbulent_flow(TV_SPEC.inner_diameter, nu),
    )
    dl.require_turbulent(nu, [(q, TV_SPEC.inner_diameter)])
    return q


def tv_valve_head(q: float) -> float:
    """Each valve's loss at flow q when the line carries q: (H1 − H2 − Σ h_f)/2."""
    h = 0.5 * (TV_HEAD - tv_pipes(q))
    if not h > 0.0:
        raise ValueError("the pipes alone take the whole head at the target")
    return h


def brent(f: Callable[[float], float], target: float, low: float, high: float, log: bool) -> float:
    """The x in [low, high] with f(x) = target, by brentq (on log x for a log variable)."""
    if log:
        root = brentq(lambda u: f(math.exp(u)) - target, math.log(low), math.log(high), xtol=1e-15)
        return math.exp(float(root))
    return float(brentq(lambda x: f(x) - target, low, high, xtol=1e-15))


@dataclass(frozen=True)
class EntrySeek:
    """A goal seek on a library value and its closed form."""

    project: dict[str, Any]
    variable: dict[str, Any]
    goal: dict[str, Any]
    forward: Callable[[float], float]
    """The closed-form goal value at variable value x."""
    inverse: float
    start: float
    start_source: str
    unit: str
    override: Callable[[float], dict[str, Any]]
    """The override that sets the value found."""
    case_value: Any = None
    """The case's value of the field, when the test checks it (None: not checked)."""
    kind_text: str | None = None
    """An entry value's kind, as the methods text writes it ('Cv 123')."""
    scenario_id: str | None = None
    replaced_override: int | None = None
    valves: tuple[str, ...] = ()
    """Valves that use the varied entry: they take each value together."""
    k_at: Callable[[float], float] | None = None
    """Their K on the valve's bore at variable value x."""


def _line_seek(material: Literal["custom", "carbon_steel"], name: str) -> EntrySeek:
    spec = line_spec(GOAL_LINE_BORE, material)
    project = line_project(spec)
    if name == "innerDiameter":

        def forward(x: float) -> float:
            return line_flow(x, line_eps(spec, x))

        target, bounds = LINE_TARGET, BORE_BOUNDS
        start = GOAL_LINE_BORE
        case_value: Any = GOAL_LINE_BORE
    else:
        assert spec.roughness is None

        def forward(x: float) -> float:
            return line_flow(GOAL_LINE_BORE, x)

        bounds = ROUGHNESS_BOUNDS
        start = dl.farshad_carbon_steel(GOAL_LINE_BORE)
        target = ROUGHNESS_TARGET_FRACTION * forward(start)
        case_value = None
    inverse = brent(forward, target, *bounds, log=True)
    if not bounds[0] < inverse < bounds[1] or not bounds[0] < start < bounds[1]:
        raise ValueError("the inverse and the start must lie inside the bounds")
    variable = {
        "kind": "pipeSpec",
        "specId": "PSL",
        "field": name,
        "lower": bounds[0],
        "upper": bounds[1],
    }
    return EntrySeek(
        project,
        variable,
        {"quantity": "link_flow", "elementId": "L1", "target": target},
        forward,
        inverse,
        start,
        "case",
        "m",
        lambda x: spec_override("PSL", name, x),
        case_value=case_value,
    )


def _cv_on_two_valves() -> EntrySeek:
    """RSG's Cv for a valve flow of 20 L/s: inverse from each valve's loss at the target,
    h = ΔP_ref Q²/(ρ_w g Q_ref²) ⇒ Q_ref = Q √(ΔP_ref/(ρ_w g h)), Cv = Q_ref/(1 US gpm)."""
    q_unit, dp = dl.FLOW_UNITS["Cv"]
    h = tv_valve_head(TV_TARGET)
    cv = TV_TARGET * math.sqrt(dp / (el.REFERENCE_WATER_DENSITY * dv.G * h)) / q_unit
    d = TV_SPEC.inner_diameter
    return EntrySeek(
        two_valve_project(),
        {
            "kind": "resistanceEntry",
            "resistanceId": TV_ENTRY.id,
            "field": "value",
            "lower": CV_BOUNDS[0],
            "upper": CV_BOUNDS[1],
        },
        {"quantity": "valve_flow", "elementId": "V1", "target": TV_TARGET},
        lambda x: tv_flow(dl.Entry(TV_ENTRY.id, "Cv", x)),
        cv,
        TV_ENTRY.value,
        "case",
        "",
        lambda x: entry_override(TV_ENTRY.id, "value", x),
        case_value=TV_ENTRY.value,
        kind_text="Cv",
        valves=("V1", "V2"),
        k_at=lambda x: dl.fluids_k("Cv", x, d),
    )


def _k_in_a_scenario() -> EntrySeek:
    """S1 sets RSG's whole coefficient to K₀ 6 at 0.09 m; its K₀ is sought for 20 L/s: inverse
    K₀ = h 2g/(Q/A₀)², h each valve's loss at the target. The search starts at the case's value,
    6 (the entry's own value, in its kind); the override is the coefficient holding the value
    found and the scenario's bore, in place of override 0."""
    d0 = SCENARIO_D0
    h = tv_valve_head(TV_TARGET)
    v0 = dv.velocity(TV_TARGET, d0)
    k0 = h * 2.0 * dv.G / (v0 * v0)
    project = two_valve_project()
    project["scenarios"] = [
        scenario("S1", "RSG as a K", [entry_override(TV_ENTRY.id, "coefficient", SCENARIO_K)])
    ]
    d = TV_SPEC.inner_diameter
    return EntrySeek(
        project,
        {
            "kind": "resistanceEntry",
            "resistanceId": TV_ENTRY.id,
            "field": "value",
            "lower": K_BOUNDS[0],
            "upper": K_BOUNDS[1],
        },
        {"quantity": "valve_flow", "elementId": "V1", "target": TV_TARGET},
        lambda x: tv_flow(dl.Entry(TV_ENTRY.id, "K", x, reference_diameter=d0)),
        k0,
        SCENARIO_K0,
        "case",
        "",
        lambda x: entry_override(
            TV_ENTRY.id, "coefficient", {"kind": "K", "value": x, "referenceDiameter": d0}
        ),
        case_value=SCENARIO_K0,
        kind_text="K",
        scenario_id="S1",
        replaced_override=0,
        valves=("V1", "V2"),
        k_at=lambda x: dl.k_at_bore(x, d0, d),
    )


SEEKS: dict[str, Callable[[], EntrySeek]] = {
    "bore_custom": lambda: _line_seek("custom", "innerDiameter"),
    "bore_farshad": lambda: _line_seek("carbon_steel", "innerDiameter"),
    "roughness_from_farshad": lambda: _line_seek("carbon_steel", "roughness"),
    "cv_on_two_valves": _cv_on_two_valves,
    "k_in_a_scenario": _k_in_a_scenario,
}


@pytest.mark.parametrize("name", list(SEEKS))
def test_derivation_is_self_consistent(name: str) -> None:
    """The closed-form inverse put back into the forward law gives the target."""
    seek = SEEKS[name]()
    target = seek.goal["target"]
    assert abs(seek.forward(seek.inverse) - target) <= 1.0e-10 * target


def _replayed(api: Api, seek: EntrySeek, override: dict[str, Any]) -> list[dict[str, Any]]:
    """The reported override applied as a scenario (a new one on the base, or in place of the
    replaced override of the scenario run) and written by hand (``scenario_patch``), each solved."""
    project = copy.deepcopy(seek.project)
    if seek.scenario_id is None:
        sc = scenario("GS1", "Goal seek 1", [override])
        project["scenarios"] = [sc]
    else:
        sc = next(s for s in project["scenarios"] if s["id"] == seek.scenario_id)
        assert seek.replaced_override is not None
        sc["overrides"][seek.replaced_override] = override
    return [api.solved(project, sc["id"]), api.solved(by_hand(project, sc).project)]


@pytest.mark.parametrize("tolerance", ["default", "tight"])
@pytest.mark.parametrize("name", list(SEEKS))
def test_goal_seek_on_an_entry_meets_the_closed_form(api: Api, name: str, tolerance: str) -> None:
    """D16 on a library value (module docstring, item 3): met; the start the case's value; with
    the default tolerance the closed form at the value found within the tolerance plus D6 of the
    target, with the smallest within D6 of it, and the value within 0.5 % of the brentq inverse
    too. D6 has no bore, roughness or coefficient, so the first is its test (dg.VariableCheck's
    'forward'): 0.5 % of a bore is 1.3 % of the flow. The second is the tighter one where the flow
    hardly depends on the value, as on a roughness. The goal's value achieved is within D6 of the
    closed form at the value found; the reported override is the field's own (a coefficient in a
    scenario that sets the entry's whole coefficient), reproducing the reported state bit for bit
    as a scenario and by hand; every valve on the entry with the same K, the entry's on its bore;
    an entry's value written with its kind."""
    seek = SEEKS[name]()
    goal = dict(seek.goal)
    if tolerance == "tight":
        goal["tolerance"] = dg.smallest_tolerance(goal["quantity"], goal["target"])
    body: dict[str, Any] = {"project": seek.project, "variables": [seek.variable], "goals": [goal]}
    if seek.scenario_id is not None:
        body["scenarioId"] = seek.scenario_id
    response = api.post(GOAL_SEEK, body)
    assert response.status_code == 200, response.text[:2000]
    data = response.json()
    result = data["result"]
    assert result["met"], result["message"]
    [variable] = result["variables"]
    assert variable["scale"] == "log", variable
    assert variable["unit"] == seek.unit, variable
    assert variable["startSource"] == seek.start_source, variable
    assert abs(variable["start"] - seek.start) <= ROUND_OFF * seek.start, (variable, seek.start)
    if seek.case_value is not None:
        assert same_json(variable["caseValue"], seek.case_value), variable
    assert variable["replacedOverride"] == seek.replaced_override, variable
    value = variable["value"]
    target = goal["target"]
    [goal_result] = result["goals"]
    forward = seek.forward(value)
    assert goal["quantity"] in ("link_flow", "valve_flow"), goal  # D6's flow floor below
    d6 = max(RELATIVE * target, FLOW_FLOOR)
    achieved = goal_result["value"]
    assert abs(achieved - forward) <= max(RELATIVE * forward, FLOW_FLOOR), (achieved, forward)
    if tolerance == "default":
        assert abs(forward - target) <= goal_result["tolerance"] + d6, (value, seek.inverse)
    else:
        assert abs(forward - target) <= d6, (value, seek.inverse)
        assert abs(value - seek.inverse) <= RELATIVE * seek.inverse, (value, seek.inverse)
    override = variable["override"]
    assert override == seek.override(value), override
    if seek.kind_text is not None:
        [item] = [i for i in result["methods"]["items"] if i.startswith("Variable 1:")]
        assert f"start {seek.kind_text} " in item, item
        assert f"found {seek.kind_text} " in item, item
    state = data["solvedState"]
    if seek.valves:
        assert seek.k_at is not None
        ks = [state["valveResults"][v]["kOpen"] for v in seek.valves]
        assert len(set(ks)) == 1, ks
        k = seek.k_at(value)
        assert abs(ks[0] - k) <= CONVERSION * k, (ks, k)
        losses = [state["valveResults"][v]["headLoss"] for v in seek.valves]
        assert abs(losses[0] - losses[1]) <= ROUND_OFF * abs(losses[0]), losses
    want = without_annotation(state)
    for replay in _replayed(api, seek, override):
        assert not differences(without_annotation(replay), want), differences(
            without_annotation(replay), want
        )


def test_every_library_variable_field_has_a_case() -> None:
    """D6: every library variable field of the models (and of x-goal-variables, log scale)
    has a goal-seek case here."""
    fields = {("pipeSpec", f) for f in get_args(goal_models.VariablePipeSpecField)} | {
        ("resistanceEntry", f) for f in get_args(goal_models.VariableResistanceEntryField)
    }
    used = {(s().variable["kind"], s().variable["field"]) for s in SEEKS.values()}
    assert fields <= used, fields - used
    schemas = TestClient(app).get("/openapi.json").json()["components"]["schemas"]
    published = schemas["GoalSeekRequest"]["x-goal-variables"]
    assert {k: v["scale"] for k, v in published["PipeSpec"].items()} == {
        "innerDiameter": "log",
        "roughness": "log",
    }
    assert {k: v["scale"] for k, v in published["ResistanceSpec"].items()} == {"value": "log"}


# --------------------------------------------------------------------------- 4. errors


def _no_echo(response: httpx.Response) -> list[str]:
    return [
        f"the response echoes {t!r}: {response.text[:400]}"
        for t in (SENTINEL, SENTINEL_DIGITS)
        if t in response.text
    ]


def test_orphaned_entries_are_reported_and_ignored(api: Api) -> None:
    """An override of a pipe spec or a resistance entry the project lacks is orphaned, whatever
    its value (a negative bore here): reported with no value and a message naming the entry, in
    the Scenario section as not applied, and ignored: the case is the base project."""
    base = coefficients()
    sc = scenario(
        "S1",
        "Gone entries",
        [
            spec_override("PSGONE", "innerDiameter", -0.1234567),
            entry_override("RSGONE", "coefficient", {"kind": "Cv", "value": 10.0}),
            entry_override("RSGONE2", "value", 5.0),
        ],
    )
    project = with_scenarios(base, sc)
    hand = by_hand(project, sc)
    assert hand.project == base, "the patcher applied an orphaned override"
    response = api.solve(project, "S1")
    assert response.status_code == 200, response.text[:2000]
    body = response.json()
    assert [o["state"] for o in body["scenario"]["overrides"]] == ["orphaned"] * 3
    problems = record_problems(body["scenario"], sc, hand)
    state, text_problems = without_scenario_text(body["solvedState"], sc, hand)
    problems += text_problems
    want = api.solve(base)
    problems += differences(comparable({**body, "solvedState": state}), comparable(want.json()))
    assert not problems, "\n".join(problems)


Mode = Literal["hand", "invalid_coefficient", "located"]

INVALID: list[tuple[str, dict[str, Any], str | None, Mode]] = [
    ("negative_bore", spec_override("PSA", "innerDiameter", -0.1234567), ".value", "hand"),
    ("bore_above_10_m", spec_override("PSA", "innerDiameter", 12.34567), ".value", "hand"),
    ("text_bore", spec_override("PSA", "innerDiameter", SENTINEL), ".value", "hand"),
    ("custom_roughness_null", spec_override("PSA", "roughness", None), "", "hand"),
    ("roughness_above_0_1_m", spec_override("PSA", "roughness", 0.1234567), ".value", "hand"),
    ("negative_roughness", spec_override("PSB", "roughness", -0.1234567), ".value", "hand"),
    ("negative_value", entry_override("RSCV", "value", -1234567.0), ".value", "hand"),
    ("zero_value", entry_override("RSK", "value", 0.0), ".value", "hand"),
    ("huge_value", entry_override("RSKV", "value", 1.234567e12), ".value", "hand"),
    (
        "k_without_its_bore",
        entry_override("RSCV", "coefficient", {"kind": "K", "value": 1.234567}),
        "",
        "hand",
    ),
    (
        "cv_with_a_bore",
        entry_override(
            "RSK", "coefficient", {"kind": "Cv", "value": 5.0, "referenceDiameter": 0.1234567}
        ),
        "",
        "hand",
    ),
    (
        "coefficient_with_another_key",
        entry_override("RSK", "coefficient", {"kind": "Cv", "value": 5.0, "note": SENTINEL}),
        ".value",
        "invalid_coefficient",
    ),
    (
        "coefficient_with_a_name",
        entry_override(
            "RSK",
            "coefficient",
            {"kind": "K", "value": 5.0, "referenceDiameter": 0.1, "name": SENTINEL},
        ),
        ".value",
        "invalid_coefficient",
    ),
    ("coefficient_not_an_object", entry_override("RSK", "coefficient", 1.234567), None, "located"),
    (
        "coefficient_of_no_kind",
        entry_override("RSK", "coefficient", {"kind": SENTINEL, "value": 5.0}),
        None,
        "located",
    ),
]
"""Invalid values (test inputs, holding the sentinel where they can): each a 400 at its override
of scenario 0, at ``...overrides.0`` or below its value (``""``: at the override itself;
``.value``: at its value or below it; None: either), never quoting it. ``hand``: the issues
are the hand-edited project's (code and message); ``invalid_coefficient``: a coefficient with
another key, the contract's code at ``.value``; ``located``: the location only."""


@pytest.mark.parametrize(
    ("override", "below", "mode"), [x[1:] for x in INVALID], ids=[x[0] for x in INVALID]
)
def test_an_invalid_entry_value_is_400_at_its_override(
    api: Api, override: dict[str, Any], below: str | None, mode: Mode
) -> None:
    """An invalid library override is 400 VALIDATION_ERROR for its scenario only (the base and
    another scenario still solve), its issues at the override (module docstring, item 4); no
    value, scenario name or entry text comes back."""
    base = coefficients()
    bad = scenario("S1", f"Bad {SENTINEL}", [override])
    good = scenario("S2", "Good", [entry_override("RSCV", "value", 800.0)])
    project = with_scenarios(base, bad, good)
    response = api.solve(project, "S1")
    assert response.status_code == 400, response.text[:2000]
    body = response.json()
    assert body["error"] == "VALIDATION_ERROR", body
    assert not _no_echo(response), _no_echo(response)
    prefix = "body.project.scenarios.0.overrides.0"
    issues = body["issues"]
    assert issues, body
    for issue in issues:
        location = issue["message"].split(": ", 1)[0]
        assert location.startswith(prefix), issue
        rest = location.removeprefix(prefix)
        assert rest == "" or rest.startswith(".value"), issue
        if below == "":
            assert rest == "", issue
        elif below is not None:
            assert rest.startswith(below), issue
    if mode == "invalid_coefficient":
        assert [i["code"] for i in issues] == ["invalid_coefficient"], issues
        assert [i["message"].split(": ", 1)[0] for i in issues] == [f"{prefix}.value"], issues
    elif mode == "hand":
        hand = by_hand(project, bad)
        want = api.solve(hand.project)
        assert want.status_code == 400, want.text[:2000]

        def errors(data: dict[str, Any]) -> list[tuple[str, str]]:
            return sorted((i["code"], i["message"].split(": ", 1)[1]) for i in data["issues"])

        assert errors(body) == errors(want.json()), (body["issues"], want.json()["issues"])
    assert api.solve(project).status_code == 200
    assert api.solve(project, "S2").status_code == 200


def test_a_value_and_its_coefficient_on_one_entry_is_400_at_the_scenario(api: Api) -> None:
    """A value and a part of it on one entry (its coefficient and its value) is a malformed
    scenario: 400 at ``body.project.scenarios.0`` for every request on the project. The same two
    on different entries, or a spec and an entry that share an id, are fine."""
    base = coefficients()
    both = scenario(
        "S1",
        "Twice",
        [
            entry_override("RSK", "coefficient", {"kind": "Cv", "value": 150.0}),
            entry_override("RSK", "value", 2.0),
        ],
    )
    for scenario_id in ("S1", None):
        response = api.solve(with_scenarios(base, both), scenario_id)
        assert response.status_code == 400, response.text[:2000]
        issues = response.json()["issues"]
        assert [i["message"].split(": ", 1)[0] for i in issues] == ["body.project.scenarios.0"], (
            issues
        )
    apart = scenario(
        "S1",
        "Apart",
        [
            entry_override("RSK", "coefficient", {"kind": "Cv", "value": 150.0}),
            entry_override("RSCV", "value", 600.0),
        ],
    )
    response = api.solve(with_scenarios(base, apart), "S1")
    assert response.status_code == 200, response.text[:2000]
    shared = copy.deepcopy(base)
    shared["resistanceLibrary"][0]["id"] = "PSA"
    for component in shared["components"]:
        if component.get("resistance") == dl.library_ref(dl.CV900.id):
            component["resistance"] = dl.library_ref("PSA")
    for c in shared["connections"]:
        for fitting in c["piping"]["fittings"]:
            if fitting.get("resistanceId") == dl.CV900.id:
                fitting["resistanceId"] = "PSA"
    assert shared["resistanceLibrary"][0]["kind"] == "Cv"
    same_id = scenario(
        "S1",
        "One id, two lists",
        [spec_override("PSA", "innerDiameter", 0.14), entry_override("PSA", "value", 600.0)],
    )
    project = with_scenarios(shared, same_id)
    response = api.solve(project, "S1")
    assert response.status_code == 200, response.text[:2000]
    assert [o["state"] for o in response.json()["scenario"]["overrides"]] == ["applied"] * 2
    want = api.solve(by_hand(project, same_id).project)
    assert not differences(
        comparable(
            {**response.json(), "solvedState": without_annotation(response.json()["solvedState"])}
        ),
        comparable({**want.json(), "solvedState": without_annotation(want.json()["solvedState"])}),
    )


BASE_DATA = [
    ("pipeSpec", "PSA", f)
    for f in ("name", "source", "materialId", "outerDiameter", "nominalSize", "id")
] + [("resistanceEntry", "RSK", f) for f in ("name", "source", "kind", "referenceDiameter", "id")]
"""An entry's base data: never a scenario target."""


@pytest.mark.parametrize(
    ("kind", "entry", "name"), BASE_DATA, ids=[f"{k}_{f}" for k, _, f in BASE_DATA]
)
def test_an_entry_s_base_data_is_not_a_target(api: Api, kind: str, entry: str, name: str) -> None:
    """Names, sources, materials, display fields, a K's kind or bore alone and ids are not
    overridable: 400 at the override, never quoting the value."""
    override = (
        spec_override(entry, name, SENTINEL)
        if kind == "pipeSpec"
        else entry_override(entry, name, SENTINEL)
    )
    response = api.solve(
        with_scenarios(coefficients(), scenario("S1", "Base data", [override])), "S1"
    )
    assert response.status_code == 400, response.text[:2000]
    issues = response.json()["issues"]
    assert issues, response.text[:2000]
    assert all(i["message"].startswith("body.project.scenarios.0.overrides.0") for i in issues), (
        issues
    )
    assert not _no_echo(response), _no_echo(response)


def _orifice_on_a_spec() -> dict[str, Any]:
    """The ``orifice_line`` reference case (OR1, a 51.15 mm bore, between two 102.3 mm custom
    pipes) with both pipes on one spec PSO holding their bore and roughness."""
    project: dict[str, Any] = copy.deepcopy(read_case(case_path("orifice_line"))["project"])
    pipe = project["connections"][0]["piping"]["pipes"][0]
    project["pipeLibrary"] = [
        {
            "id": "PSO",
            "name": "Meter run",
            "source": "Test input: the orifice_line case's pipe",
            "materialId": pipe["materialId"],
            "innerDiameter": pipe["innerDiameter"],
            "roughness": pipe["roughness"],
        }
    ]
    for c in project["connections"]:
        c["piping"]["pipes"] = [
            {"specId": "PSO", "length": p["length"]} for p in c["piping"]["pipes"]
        ]
    return project


def test_a_bore_that_makes_beta_one_fails_as_the_hand_edited_project(api: Api) -> None:
    """A scenario that sets the meter run's spec bore (0.05 m) below the plate's bore (51.15 mm),
    β ≥ 1, fails as the hand-edited project does: the same status, error and issues (an
    ORIFICE_OUT_OF_RANGE among them), the message naming the scenario by id."""
    base = _orifice_on_a_spec()
    assert api.solve(base).status_code == 200
    sc = scenario("S7", "Small run", [spec_override("PSO", "innerDiameter", 0.05)])
    project = with_scenarios(base, sc)
    got = api.solve(project, "S7")
    want = api.solve(by_hand(project, sc).project)
    assert want.status_code == 422, want.text[:2000]
    assert got.status_code == 422, got.text[:2000]
    g, w = got.json(), want.json()
    assert g["error"] == w["error"], (g["error"], w["error"])
    assert "S7" in g["message"], g["message"]
    assert not differences(g["issues"], w["issues"]), differences(g["issues"], w["issues"])
    assert "ORIFICE_OUT_OF_RANGE" in [i["code"] for i in w["issues"]], w["issues"]


def _seek_body(project: dict[str, Any], variable: dict[str, Any]) -> dict[str, Any]:
    return {
        "project": project,
        "variables": [variable],
        "goals": [{"quantity": "link_flow", "elementId": "L1", "target": 0.05}],
    }


def _bounded(kind: str, entry: str, name: str, lower: float, upper: float) -> dict[str, Any]:
    key = "specId" if kind == "pipeSpec" else "resistanceId"
    return {"kind": kind, key: entry, "field": name, "lower": lower, "upper": upper}


VARIABLE_ERRORS: list[tuple[str, dict[str, Any], int, str, str | None]] = [
    (
        "roughness_lower_bound_zero",
        _bounded("pipeSpec", "PSA", "roughness", 0.0, 1.0e-3),
        400,
        "body.variables.0.lower",
        None,
    ),
    (
        "bore_above_the_field",
        _bounded("pipeSpec", "PSA", "innerDiameter", 0.1, 12.34567),
        400,
        "body.variables.0.upper",
        None,
    ),
    (
        "value_below_the_field",
        _bounded("resistanceEntry", "RSCV", "value", -1234567.0, 900.0),
        400,
        "body.variables.0.lower",
        None,
    ),
    (
        "unused_entry",
        _bounded("resistanceEntry", "RSUNUSED", "value", 1.0, 100.0),
        400,
        "body.variables.0",
        "VARIABLE_NOT_APPLICABLE",
    ),
    (
        "unused_spec",
        _bounded("pipeSpec", "PSUNUSED", "innerDiameter", 0.05, 0.5),
        400,
        "body.variables.0",
        "VARIABLE_NOT_APPLICABLE",
    ),
    (
        "unknown_spec",
        _bounded("pipeSpec", "PSNONE", "innerDiameter", 0.05, 0.5),
        404,
        "body.variables.0",
        "UNKNOWN_PIPE_SPEC",
    ),
    (
        "unknown_entry",
        _bounded("resistanceEntry", "RSNONE", "value", 1.0, 100.0),
        404,
        "body.variables.0",
        "UNKNOWN_RESISTANCE",
    ),
]
"""Goal-seek variables on library values that are refused (test inputs): the status, the exact
location and, where the contract names one, the code."""


@pytest.mark.parametrize(
    ("variable", "status", "location", "code"),
    [x[1:] for x in VARIABLE_ERRORS],
    ids=[x[0] for x in VARIABLE_ERRORS],
)
def test_a_library_variable_that_cannot_be_searched_is_refused(
    api: Api, variable: dict[str, Any], status: int, location: str, code: str | None
) -> None:
    """A roughness (log scale) needs a lower bound above 0; bounds are the field's own; an entry
    no element of the case uses moves no goal (400 VARIABLE_NOT_APPLICABLE); an unknown entry is
    404. One issue, at its variable by index; no bound comes back."""
    project = coefficients()
    project["pipeLibrary"].append(dl.Spec("PSUNUSED", 0.2, name="Spare spec").json())
    response = api.post(GOAL_SEEK, _seek_body(project, variable))
    assert response.status_code == status, response.text[:2000]
    body = response.json()
    [issue] = body["issues"]
    assert issue["message"].split(": ", 1)[0] == location, issue
    if code is not None:
        assert issue["code"] == code, issue
    assert not _no_echo(response), _no_echo(response)


def test_a_bore_bound_at_which_the_network_refuses_is_400_by_index(api: Api) -> None:
    """The network is built at each bound: a meter run bore below the orifice plate's (β ≥ 1)
    as the lower bound is 400 at ``body.variables.0.lower``, never quoting it."""
    body = {
        "project": _orifice_on_a_spec(),
        "variables": [_bounded("pipeSpec", "PSO", "innerDiameter", 0.04123456789, 0.3)],
        "goals": [{"quantity": "orifice_flow", "elementId": "OR1", "target": 0.015}],
    }
    response = api.post(GOAL_SEEK, body)
    assert response.status_code == 400, response.text[:2000]
    data = response.json()
    assert data["error"] == "VALIDATION_ERROR", data
    [issue] = data["issues"]
    assert issue["message"].startswith("body.variables.0.lower"), issue
    for text in (SENTINEL_DIGITS, "0.0412"):
        assert text not in issue["message"], (text, issue)
