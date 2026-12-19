"""Smoke test of the library scenario corpus check (``library_scenario_check``; the library
scenario slice): a selection of the corpus goes through the same checks as ``python -m
tests.differential.library_scenario_check``, and none may differ. The selection must reach every
kind of change the check draws (a spec's bore, a custom spec's roughness, a library material's
roughness set to null, an entry's value and its whole coefficient) and at least one goal seek
that met its goal, so that a check that compared nothing would fail here. And the check itself
must catch a hand-edited value one unit in the last place off, and a goal seek whose reported
override does not give its state."""

import math
from collections import Counter
from typing import Any

import pytest

from tests.differential import library_scenario_check as lsc
from tests.differential.corpus import items, load

SELECTION = ("ref_", "unit_", "ladder_7", "fuzz_00", "fuzzfc_100")
"""Name prefixes of the corpus items checked here (a fast selection that holds every kind)."""


@pytest.fixture(scope="module")
def records() -> list[dict[str, Any]]:
    chosen = [i for i in items() if i[0].startswith(SELECTION)]
    return lsc.check_all(chosen, workers=1, stride=4)


def test_the_selection_differs_nowhere(records: list[dict[str, Any]]) -> None:
    different = [(r["name"], r["differences"]) for r in records if r["differences"]]
    assert different == []


def test_the_selection_reaches_every_kind_of_change(records: list[dict[str, Any]]) -> None:
    counts: Counter[str] = Counter()
    for r in records:
        counts.update(r["counts"])
    for kind in (
        "pipeSpec.innerDiameter",
        "pipeSpec.roughness",
        "resistanceEntry.value",
        "resistanceEntry.coefficient",
    ):
        assert counts[kind] > 0, kind
    assert sum(r["goalSeek"] == "met" for r in records) > 0
    assert sum(r["outcome"] == "converged" for r in records) > 0


def test_a_hand_edit_one_ulp_off_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    name, spec = next(i for i in items() if i[0].startswith("ref_"))
    project = load(spec)
    real = lsc.by_hand

    def off(base: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
        data = real(base, changes)
        first = data["pipeLibrary"][0]
        first["innerDiameter"] = math.nextafter(first["innerDiameter"], math.inf)
        return data

    monkeypatch.setattr(lsc, "by_hand", off)
    record = lsc.check(name, project)
    assert any(d.startswith("(b)") for d in record["differences"]), record


def test_a_replay_that_differs_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    name, spec = next(i for i in items() if i[0].startswith("ref_"))
    project = load(spec)
    real = lsc.goal_seek_case

    def wrong(request: Any) -> Any:
        outcome = real(request)
        variable = outcome.result.variables[0]
        if variable.override is not None and variable.value is not None:
            moved = variable.override.model_copy(update={"value": variable.value * 1.01})
            variables = [variable.model_copy(update={"override": moved})]
            result = outcome.result.model_copy(update={"variables": variables})
            return type(outcome)(result, outcome.state, outcome.scenario)
        return outcome

    monkeypatch.setattr(lsc, "goal_seek_case", wrong)
    record = lsc.check(name, project, goal_seek=True)
    if record["goalSeek"] in ("met", "run"):
        assert any(d.startswith("(h)") for d in record["differences"]), record
    else:
        pytest.skip(f"no goal seek on {name}: {record['goalSeek']}")
