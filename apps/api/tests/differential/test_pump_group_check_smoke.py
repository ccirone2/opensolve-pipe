"""Smoke test of the pump group corpus check (``pump_group_check``, proposal pump-groups.md
§9.1, §9.2): the reference cases, the unit-test data networks, the ladders and a few seeds of
each fuzz profile go through the same checks as ``python -m tests.differential.pump_group_check``
(the pumps alone, t3, on the reference cases, the unit-test networks and the first ten seeds of
each fuzz profile), and none may break a rule but the known API defects listed in
``KNOWN_API_DEFECTS``. The selection must reach parallel, series and mixed stations and
refusals, group system curves on every default-range rule, invariance and one-member
comparisons with points of every common reason, so that a check that compared nothing would
fail here; the second finder is tested on hand-built networks (a closed loop with one expansion
tank, a dead end, a reversed member, a PRV in a leg, pumps returning to the tank they draw
from); the checks read relief valves and an orifice plate inside stations, and a duty at zero
flow (``tests/unit/relief_stations.py``); and the checks must catch falsified results: a moved
S, a wrong interior, a perturbed route loss, a reported loss that does not add up, a point's
flow changed, a wrong arrangement, duty check and grid, a refusal that names the wrong
elements; and for the group system curve a perturbed rise, a moved isDuty, a wrong range or
grid, a reason beside a rise, a pump's words, a disagreement nothing explains, a verdict
flipped on a vertical part beyond the checked range (whose duty point the check requests again),
a one-member point or message changed, and an invariance point that differs. Stations whose S's
part is D's (a bypass inside, CLAUDE.md D21 1.6.4, loose ends B1; ``tests/unit/bypass_stations.py``:
CS-5's headers, PG12's network, two bypasses) are read along the bypass with their outcomes
pinned, and the checks must catch a read station reported with S on its discharge side, a
reversal naming a member that faces S -> D, a two-bypass station (not read) reported oriented or
refused, and a ``find_station`` whose bypass reading is skipped. A member held running above
its shutoff head (CLAUDE.md D9 as of 1.6.5; ``tests/unit/data/held_pumps``) is counted, and
verified where its head closed is the rise, and the checks must catch one above its curve's
highest point, at a reverse flow, speed-controlled, or held where its closed state would hold; a
duty check that disagrees where the solve holds a member is left out of the fraction, and any
other still counts. The full corpus run is the command-line tool."""

import copy
import dataclasses
import importlib
import json
import math
from collections import Counter
from typing import Any

import pytest

from opensolve_pipe.models.components import Pump
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.results import SolvedState
from opensolve_pipe.services import pump_groups
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import (
    GroupCurve,
    NotAStationError,
    Station,
    find_station,
    group_curve,
    group_system_curve,
)
from opensolve_pipe.services.solver import solve_project, system_curve
from opensolve_pipe.services.solver.builder import BuiltNetwork, build_network
from opensolve_pipe.services.solver.status import HTOL
from opensolve_pipe.services.solver.system_curve import default_flow_max
from tests.differential.corpus import API_ROOT, items
from tests.differential.pump_group_check import (
    DUTY_RTOL,
    HEAD_FLOOR,
    NUM_POINTS,
    ONE_POINTS,
    SYSTEM_POINTS,
    CurveRecord,
    Found,
    Graph,
    _duty_check,
    _held,
    _piping,
    _system_duty_check,
    bypass_reading,
    check_all,
    check_group,
    check_one,
    closed_head_is_rise,
    curve_problems,
    edited_members,
    excursions,
    expected_flow_max,
    graph_of,
    in_station_words,
    inside_a_bead,
    invariance_problems,
    one_member_problems,
    one_station_problems,
    refusal_problems,
    second_station,
    separators,
    station_problems,
    structure,
    summarize,
    system_problems,
    view_of,
    violations_of,
)
from tests.differential.pump_group_random import check_seed
from tests.unit import bypass_stations as bs
from tests.unit import relief_stations as rs
from tests.unit import test_system_curve_move_engine as engine
from tests.unit import test_system_curve_reasons as reasons
from tests.unit.helpers import connection, project_dict, reservoir

SMOKE = (
    [f"fuzz_{s}" for s in range(40)]
    + [f"fuzzfc_{s}" for s in range(10_000, 10_040)]
    + [f"fuzzaf_{s}" for s in range(20_000, 20_040)]
)

KNOWN_API_DEFECTS: dict[tuple[str, tuple[str, ...]], str] = {}
"""Groups of the smoke selection a known API defect makes break a rule, with the start of every
violation it causes: none. (``fuzzaf_20002`` PU2/PU4, whose outlet D is a tee's port leading
only to an assigned-flow node, raised KeyError in ``group_system_curve`` in the first build,
where the outer loop reported the part beyond D as disconnected and looked up the tee, held
closed inside the station, among the system network's branches; fixed, and
``test_a_station_delivering_to_an_assigned_flow_only`` is the minimal case. The stations whose
outside is a loop, fuzzfc_10001 PU4/PU8, fuzzfc_10002 PU7/PU8 and fuzzfc_10039 PU4/PU5, that
``find_station`` once refused as NO_SEPARATING_PORTS, are found since its cut is searched again
toward a single place that is not a pump's own port; ``test_a_closed_loop_with_one_tank_is_a_
station`` is the minimal case.)"""

_FIRST_SEEDS = {
    f"{prefix}_{first + i}"
    for prefix, first in (("fuzz", 0), ("fuzzfc", 10_000), ("fuzzaf", 20_000))
    for i in range(10)
}
ONE_MEMBER = frozenset(
    name for name, _ in items() if name.startswith(("ref_", "unit_")) or name in _FIRST_SEEDS
)
"""Projects of the smoke selection whose every pump is checked alone (t3); the ladders' and the
other fuzz seeds' pumps are checked by the command-line run, to keep this test short."""


def _selection() -> list[tuple[str, Any]]:
    return [
        t for t in items() if t[0].startswith(("ref_", "unit_", "ladder_")) or t[0] in set(SMOKE)
    ]


def test_the_smoke_selection_breaks_no_rule_but_the_known_api_defect() -> None:
    records = check_all(_selection(), workers=1, one_member=ONE_MEMBER)
    report = summarize(records)
    broken = {
        (r["name"], tuple(g["members"])): g["violations"]
        for r in records
        for g in r.get("groups", [])
        if g.get("violations")
    } | {
        (r["name"], (p["pump"],)): p["violations"]
        for r in records
        for p in r.get("pumps", [])
        if p.get("violations")
    }
    unexpected = {k: v for k, v in broken.items() if k not in KNOWN_API_DEFECTS}
    assert not unexpected, "\n".join(report)
    for key, start in KNOWN_API_DEFECTS.items():
        assert key in broken, f"{key} no longer breaks a rule: remove it from KNOWN_API_DEFECTS"
        assert all(v.startswith(start) for v in broken[key]), broken[key]
    assert not [v for v in violations_of(records) if v.startswith("(d) ")]  # the fraction rule
    outcomes = Counter(r["outcome"] for r in records)
    assert outcomes["load_error"] == outcomes["crash"] == 0, outcomes
    groups = [g for r in records for g in r.get("groups", [])]
    stations = Counter(g["arrangement"] for g in groups if g["outcome"] == "station")
    assert stations["parallel"] >= 2
    assert stations["series"] >= 4
    assert stations["mixed"] >= 1
    reasons = Counter(code for g in groups for code in g.get("reasons", []))
    for code in (
        "NO_SEPARATING_PORTS",
        "FIXED_HEAD_INSIDE",
        "OTHER_PUMP_INSIDE",
        "MEMBER_REVERSED",
        "MEMBERS_OPPOSED",
        "PRESSURE_CONTROL_INSIDE",
    ):
        assert reasons[code] >= 1, (code, reasons)
    counts: Counter[str] = Counter()
    for g in groups:
        counts.update(g.get("counts", {}))
    assert counts["converged_station"] >= 10, counts
    assert counts["points"] >= 100, counts
    # a member held running above its shutoff head (CLAUDE.md D9 as of 1.6.5), verified, and a
    # duty check disagreeing where the solve holds one (unit_parallel_51221, unit_parallel_50647)
    assert counts["held_above_shutoff: verified"] >= 1, counts
    assert counts["duty_disagrees_held"] >= 1, counts
    assert {r["profile"] for r in records if r["outcome"] == "checked"} >= {
        "ref",
        "unit",
        "ladder",
        "fuzz",
        "fuzzfc",
        "fuzzaf",
    }
    # the group system curve (t1, t2) and the pumps alone (t3) compared something of each kind
    assert counts["system_curves"] >= 20, counts
    assert counts["system_pressure_control_inside"] >= 5, counts
    for rule in ("group curve", "duty", "fallback"):
        assert counts[f"default_range: {rule}"] >= 1, (rule, counts)
    assert counts["system_agrees"] >= 15, counts
    # the default range starts at the lower of 0 and the duty's flow: the duty is always a point
    assert counts["duty_outside_range"] == 0, counts
    assert counts["system_disagrees: zero station flow"] >= 1, counts
    assert counts["invariance_curves"] >= 40, counts
    assert counts["invariance_points"] >= 300, counts
    pumps = [p for r in records for p in r.get("pumps", [])]
    one: Counter[str] = Counter()
    for p in pumps:
        one.update(p.get("counts", {}))
    assert {r["name"] for r in records if r.get("pumps")} == ONE_MEMBER & {
        r["name"] for r in records if r["outcome"] == "checked"
    }
    assert one["one_compared"] >= 60, one
    assert one["one_points"] >= 600, one
    assert one["one_messages"] >= 100, one
    for code in ("beyond_limit", "no_way_through", "not_converged", "no_steady_state_found"):
        assert one[f"one_point:{code}"] >= 1, (code, one)
    assert one["one_duty_flow: equal"] + one["one_duty_flow: within D6"] >= 1, one
    assert sum(p["outcome"] == "refused" for p in pumps) >= 1  # a pump on a dead end
    # stations whose S's part is D's, read along the bypass (B1): each outcome reached
    bypass = Counter(g["bypass"] for g in groups if "bypass" in g)
    for outcome in (
        "read: accepted",
        "read: MEMBERS_OPPOSED",
        "read: MEMBER_REVERSED",
        "not read: undecided",
    ):
        assert bypass[outcome] >= 1, (outcome, bypass)


# --------------------------------------------------------------------------- hand-built networks


def _fixture(name: str) -> dict[str, Any]:
    path = API_ROOT / "tests" / "reference" / "cases" / f"{name}.json"
    data: dict[str, Any] = json.loads(path.read_text())["project"]
    return copy.deepcopy(data)


def _component(data: dict[str, Any], cid: str) -> dict[str, Any]:
    return next(c for c in data["components"] if c["id"] == cid)


def _connection(data: dict[str, Any], cid: str) -> dict[str, Any]:
    return next(c for c in data["connections"] if c["id"] == cid)


def _crane(data: dict[str, Any]) -> dict[str, Any]:
    """``pumps_in_parallel`` with Crane tees: the tee paths lose head on each member's way."""
    for cid in ("T1", "T2"):
        _component(data, cid)["lossModel"] = "crane"
    return data


def closed_loop() -> dict[str, Any]:
    """``pumps_in_parallel`` closed on itself: T2's outlet returns through T3 to T1's inlet, and
    the reservoir R1 is the loop's one expansion tank on T3's branch (R2 removed)."""
    data = _fixture("pumps_in_parallel")
    data["components"] = [c for c in data["components"] if c["id"] != "R2"]
    tee = copy.deepcopy(_component(data, "T1"))
    tee.update(id="T3", name="Tee T3", elevation=0.0)
    data["components"].append(tee)
    feed = _connection(data, "L1")
    tank = copy.deepcopy(feed)
    tank.update(id="L0", toComponentId="T3", toPortId="branch")
    feed.update(fromComponentId="T3", fromPortId="run_outlet")
    _connection(data, "L2").update(toComponentId="T3", toPortId="run_inlet")
    data["connections"].append(tank)
    return data


def dead_end(fixture: str) -> dict[str, Any]:
    """``fixture`` (``pumps_in_parallel`` or ``pumps_in_series``) with the delivery reservoir R2
    replaced by a plug."""
    data = _fixture(fixture)
    r2 = _component(data, "R2")
    r2.clear()
    r2.update(
        id="R2",
        name="Plug R2",
        elevation=20.0,
        type="plug",
        ports=[{"id": "port_1", "nominalSize": 0.1016, "direction": "bidirectional"}],
    )
    return data


def reversed_member() -> dict[str, Any]:
    """``pumps_in_parallel`` with PB turned round (suction on T2's side)."""
    data = _fixture("pumps_in_parallel")
    _connection(data, "LB1")["toPortId"] = "discharge"
    _connection(data, "LB2")["fromPortId"] = "suction"
    return data


def prv_in_leg() -> dict[str, Any]:
    """``pumps_in_parallel`` with an active PRV in PA's discharge leg."""
    data = _fixture("pumps_in_parallel")
    leg = _connection(data, "LA2")
    after = copy.deepcopy(leg)
    after.update(id="LA3", fromComponentId="V1", fromPortId="outlet")
    leg.update(toComponentId="V1", toPortId="inlet")
    data["connections"].append(after)
    ports = [
        {"id": p, "nominalSize": 0.1016, "direction": "bidirectional"} for p in ("inlet", "outlet")
    ]
    data["components"].append(
        {
            "id": "V1",
            "name": "PRV V1",
            "elevation": 0.5,
            "ports": ports,
            "type": "valve",
            "valveType": "prv",
            "status": "active",
            "setpoint": 150000.0,
        }
    )
    return data


def _net(
    reservoirs: dict[str, int],
    pumps: dict[str, float],
    pipes: list[tuple[str, str]],
    tees: tuple[str, ...] = (),
    valves: dict[str, str] | None = None,
    plugs: tuple[str, ...] = (),
    assigned: dict[str, float] | None = None,
) -> dict[str, Any]:
    """A network of ``pumps_in_parallel``'s parts: reservoirs with that many nozzles (R1's level),
    ideal tees, pumps of PA's curve at the given speeds, valves of the given types and plugs,
    joined by LA1's piping; ``pipes`` as ("COMP.port", "COMP.port")."""
    data = _fixture("pumps_in_parallel")
    proto = {c["id"]: c for c in data["components"]}
    pipe = _connection(data, "LA1")

    def ports(*ids: str) -> list[dict[str, Any]]:
        return [{"id": i, "nominalSize": 0.1016, "direction": "bidirectional"} for i in ids]

    comps: list[dict[str, Any]] = []
    for cid, n in reservoirs.items():
        res = copy.deepcopy(proto["R1"])
        res.update(id=cid, name=cid, ports=ports(*(f"port_{i + 1}" for i in range(n))))
        comps.append(res)
    for cid in tees:
        tee = copy.deepcopy(proto["T1"])
        tee.update(id=cid, name=cid, lossModel="ideal")
        comps.append(tee)
    for cid, speed in pumps.items():
        pump = copy.deepcopy(proto["PA"])
        pump.update(id=cid, name=cid, speed=speed)
        comps.append(pump)
    for cid, kind in (valves or {}).items():
        valve: dict[str, Any] = {
            "id": cid,
            "name": cid,
            "elevation": 0.5,
            "ports": ports("inlet", "outlet"),
            "type": "valve",
            "valveType": kind,
        }
        if kind in ("prv", "psv"):
            valve["setpoint"] = 2.0e5
        comps.append(valve)
    for cid in plugs:
        comps.append(
            {"id": cid, "name": cid, "elevation": 0.5, "type": "plug", "ports": ports("port_1")}
        )
    for cid, flow in (assigned or {}).items():
        comps.append(
            {
                "id": cid,
                "name": cid,
                "elevation": 0.0,
                "type": "assigned_flow",
                "flow": flow,
                "ports": ports("port_1"),
            }
        )
    conns = []
    for i, (a, b) in enumerate(pipes):
        conn = copy.deepcopy(pipe)
        (fa, fp), (ta, tp) = a.split("."), b.split(".")
        conn.update(
            id=f"C{i + 1}", fromComponentId=fa, fromPortId=fp, toComponentId=ta, toPortId=tp
        )
        conns.append(conn)
    data["components"], data["connections"] = comps, conns
    return data


TWO = {"PA": 1.0, "PB": 0.85}
TANK_LAYOUTS: dict[str, tuple[dict[str, Any], tuple[str, ...]]] = {
    # pumps on a tank's nozzles delivering through a header back into it
    "nozzles_into_a_header": (
        _net(
            {"R": 3},
            TWO,
            [
                ("R.port_1", "PA.suction"),
                ("R.port_2", "PB.suction"),
                ("PA.discharge", "T2.run_inlet"),
                ("PB.discharge", "T2.branch"),
                ("T2.run_outlet", "R.port_3"),
            ],
            tees=("T2",),
        ),
        ("PA", "PB"),
    ),
    # a suction header from the tank, each pump back into a nozzle of its own
    "a_header_into_nozzles": (
        _net(
            {"R": 3},
            TWO,
            [
                ("R.port_1", "T1.run_inlet"),
                ("T1.run_outlet", "PA.suction"),
                ("T1.branch", "PB.suction"),
                ("PA.discharge", "R.port_2"),
                ("PB.discharge", "R.port_3"),
            ],
            tees=("T1",),
        ),
        ("PA", "PB"),
    ),
    # each pump from a nozzle into a nozzle of its own
    "nozzle_to_nozzle": (
        _net(
            {"R": 4},
            TWO,
            [
                ("R.port_1", "PA.suction"),
                ("R.port_2", "PB.suction"),
                ("PA.discharge", "R.port_3"),
                ("PB.discharge", "R.port_4"),
            ],
        ),
        ("PA", "PB"),
    ),
    # headers on both sides of the pumps, both on the tank: the tees are the places
    "headers_on_one_tank": (
        _net(
            {"R": 2},
            TWO,
            [
                ("R.port_1", "T1.run_inlet"),
                ("T1.run_outlet", "PA.suction"),
                ("T1.branch", "PB.suction"),
                ("PA.discharge", "T2.run_inlet"),
                ("PB.discharge", "T2.branch"),
                ("T2.run_outlet", "R.port_2"),
            ],
            tees=("T1", "T2"),
        ),
        ("PA", "PB"),
    ),
    # PA with a check-valve bypass and PB beside it, both back into the tank through T3
    "a_bypassed_booster": (
        _net(
            {"R": 3},
            TWO,
            [
                ("R.port_1", "T1.run_inlet"),
                ("T1.run_outlet", "PA.suction"),
                ("PA.discharge", "T2.run_inlet"),
                ("T1.branch", "CV.inlet"),
                ("CV.outlet", "T2.branch"),
                ("R.port_2", "PB.suction"),
                ("PB.discharge", "T3.branch"),
                ("T2.run_outlet", "T3.run_inlet"),
                ("T3.run_outlet", "R.port_3"),
            ],
            tees=("T1", "T2", "T3"),
            valves={"CV": "check"},
        ),
        ("PA", "PB"),
    ),
    # PB piped backwards between a nozzle and the header
    "piped_against_each_other": (
        _net(
            {"R": 3},
            TWO,
            [
                ("R.port_1", "PA.suction"),
                ("R.port_2", "PB.discharge"),
                ("PA.discharge", "T2.run_inlet"),
                ("PB.suction", "T2.branch"),
                ("T2.run_outlet", "R.port_3"),
            ],
            tees=("T2",),
        ),
        ("PA", "PB"),
    ),
    # three pumps on the tank, PC piped backwards
    "a_minority_reversed": (
        _net(
            {"R": 4},
            {"PA": 1.0, "PB": 0.85, "PC": 0.9},
            [
                ("R.port_1", "PA.suction"),
                ("R.port_2", "PB.suction"),
                ("R.port_3", "PC.discharge"),
                ("PA.discharge", "T2.run_inlet"),
                ("PB.discharge", "T2.branch"),
                ("T2.run_outlet", "T3.run_inlet"),
                ("PC.suction", "T3.branch"),
                ("T3.run_outlet", "R.port_4"),
            ],
            tees=("T2", "T3"),
        ),
        ("PA", "PB", "PC"),
    ),
    # PA straight on the tank, PB through a tee whose branch is plugged, both back through T2
    "one_pump_on_the_nozzles": (
        _net(
            {"R": 3},
            TWO,
            [
                ("R.port_1", "PA.suction"),
                ("PA.discharge", "T2.run_inlet"),
                ("T2.run_outlet", "R.port_2"),
                ("R.port_3", "T1.run_inlet"),
                ("T1.run_outlet", "PB.suction"),
                ("PB.discharge", "T2.branch"),
                ("T1.branch", "X.port_1"),
            ],
            tees=("T1", "T2"),
            plugs=("X",),
        ),
        ("PA", "PB"),
    ),
}


@dataclasses.dataclass
class Case:
    project: Project
    built: BuiltNetwork
    graph: Graph
    state: SolvedState


def _case(data: dict[str, Any]) -> Case:
    project = Project.model_validate(data)
    built = build_network(project, fluid_properties(project.fluid))
    return Case(project, built, graph_of(built), solve_project(project))


def _labels(case: Case, found: Found) -> set[str]:
    return {case.graph.label[v] for v in found.pair}


def _group(case: Case, members: tuple[str, ...]) -> dict[str, Any]:
    return check_group(case.project, case.built, case.graph, case.state, members, "pair")


def test_the_second_finder_on_the_reference_stations() -> None:
    parallel = _case(_fixture("pumps_in_parallel"))
    found = second_station(parallel.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert found.live
    assert not found.loop
    assert _labels(parallel, found) == {"T1:run_inlet", "T2:run_outlet"}
    assert _group(parallel, ("PA", "PB"))["violations"] == []
    series = _case(_fixture("pumps_in_series"))
    found = second_station(series.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert _labels(series, found) == {"PA:suction", "PB:discharge"}
    one = second_station(series.graph, ["PB"])
    assert isinstance(one, Found)
    assert _labels(series, one) == {"PB:suction", "PB:discharge"}


def test_a_dead_end_is_a_station_through_which_no_flow_passes() -> None:
    """Pumps in series delivering into a plug: by the definition the plug's pipe is the rest at
    D, a dead end; nothing can flow, so the API's refusal (one place) is counted, not a
    violation."""
    case = _case(dead_end("pumps_in_series"))
    found = second_station(case.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert not found.live
    assert _labels(case, found) == {"PA:suction", "PB:discharge"}
    record = _group(case, ("PA", "PB"))
    assert record["outcome"] == "refused"
    assert record["reasons"] == ["NO_SEPARATING_PORTS"]
    assert record["violations"] == []
    assert record["dead_end_refused"]


def test_parallel_pumps_into_a_dead_end_face_each_other() -> None:
    """Parallel pumps delivering into a plug: the smallest part meeting the rest at two places
    is the pumps and their delivery side, between the two suctions, where the pumps face each
    other; the definition and the API both refuse it as MEMBERS_OPPOSED (as many face each way)."""
    case = _case(dead_end("pumps_in_parallel"))
    found = second_station(case.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert found.live
    assert found.loop
    assert _labels(case, found) == {"PA:suction", "PB:suction"}
    record = _group(case, ("PA", "PB"))
    assert record["reasons"] == ["MEMBERS_OPPOSED"]
    assert record["violations"] == []
    assert not record["counts"].get("reason_differs")


def test_a_closed_loop_with_one_tank_is_a_station() -> None:
    case = _case(closed_loop())
    assert case.state.converged
    assert all(case.state.pump_results[m].operating_flow > 0.0 for m in ("PA", "PB"))
    found = second_station(case.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert found.live
    assert found.loop
    assert _labels(case, found) == {"T1:run_inlet", "T2:run_outlet"}
    assert _group(case, ("PA", "PB"))["violations"] == []


TANK_OUTCOMES: dict[str, tuple[str, ...] | list[tuple[str, list[str]]]] = {
    "nozzles_into_a_header": ("R", "T2:run_outlet", "parallel"),
    "a_header_into_nozzles": ("T1:run_inlet", "R", "parallel"),
    "nozzle_to_nozzle": [("NO_SEPARATING_PORTS", ["PA", "PB"])],
    "headers_on_one_tank": ("T1:run_inlet", "T2:run_outlet", "parallel"),
    "a_bypassed_booster": [("NO_SEPARATING_PORTS", ["PB", "T1", "T3"])],
    "piped_against_each_other": [("MEMBERS_OPPOSED", ["PA", "PB"])],
    "a_minority_reversed": [("MEMBER_REVERSED", ["PC"])],
    "one_pump_on_the_nozzles": ("R", "T2:run_outlet", "parallel"),
}
"""What ``find_station`` gives for each of ``TANK_LAYOUTS``: a station (S, D, arrangement) or the
refusal's (code, ids). A tank taken whole is a place only where every member faces from one
place to the other (or members face both ways, refused for that): in ``nozzle_to_nozzle`` and
``a_bypassed_booster`` every pair with the tank has a member circulating through the tank, or
none telling the places apart, so they are refused at the places the loop's search finds."""


@pytest.mark.parametrize("name", sorted(TANK_LAYOUTS))
def test_pumps_returning_to_their_tank(name: str) -> None:
    """The layouts of a tank closing the members' loop (proposal §14) against the definition's
    rule for a tank taken whole, the outcome pinned, and the whole group checked (curve too)."""
    data, members = TANK_LAYOUTS[name]
    case = _case(data)
    assert case.state.converged
    expected = TANK_OUTCOMES[name]
    if isinstance(expected, list):
        refusal = _refusal(case, list(members))
        assert [(i.code, i.component_ids) for i in refusal.issues] == expected
    else:
        st = find_station(case.project, case.built, list(members))
        ports = [
            p.component_id if p.port_id is None else f"{p.component_id}:{p.port_id}"
            for p in (st.inlet_port, st.outlet_port)
        ]
        assert (*ports, st.arrangement) == expected
    record = _group(case, members)
    assert record["violations"] == []


def test_a_lift_that_leaves_a_station_find_station_accepts_explains() -> None:
    """A random network of the review (seed 6049): lifting the other pumps P0 and P1 leaves a
    station whose members do not tell its places apart but lie on a way between them, which
    ``find_station`` accepts; it explains the refusal alone. (Requiring every member to face
    one way skipped it, and lifting the assigned flow too then named A0 and the PSV V1, which
    lie outside the station the definition gives.)"""
    data = _net(
        {"R0": 4, "R1": 1},
        {"P0": 1.0, "P1": 1.0, "P2": 1.0, "P3": 1.0},
        [
            ("A0.port_1", "V1.outlet"),
            ("P1.discharge", "T0.run_inlet"),
            ("P1.suction", "T2.branch"),
            ("P2.suction", "T2.run_outlet"),
            ("T0.branch", "V0.outlet"),
            ("P0.suction", "P2.discharge"),
            ("V0.inlet", "T1.branch"),
            ("T1.run_inlet", "V1.inlet"),
            ("R0.port_3", "P0.discharge"),
            ("R0.port_2", "R1.port_1"),
            ("R0.port_1", "T2.run_inlet"),
            ("R0.port_4", "P3.discharge"),
            ("P3.suction", "T0.run_outlet"),
            ("T1.run_outlet", "X1.port_1"),
        ],
        tees=("T0", "T1", "T2"),
        valves={"V0": "check", "V1": "psv"},
        plugs=("X1",),
        assigned={"A0": 0.001},
    )
    project = Project.model_validate(data)
    built = build_network(project, fluid_properties(project.fluid))
    with pytest.raises(NotAStationError) as raised:
        find_station(project, built, ["P2", "P3"])
    assert [(i.code, i.component_ids) for i in raised.value.issues] == [
        ("OTHER_PUMP_INSIDE", ["P0", "P1"])
    ]
    graph = graph_of(built)
    assert (
        refusal_problems(
            project,
            built,
            graph,
            ["P2", "P3"],
            raised.value,
            second_station(graph, ["P2", "P3"]),
            Counter(),
        )
        == []
    )


def test_random_networks_break_no_rule() -> None:
    """``pump_group_random``'s first 300 networks (the command-line tool runs as many as asked):
    the station finder against the second finder, and the lift candidates against lifting every
    boundary, with no violation; the selection reaches stations, the tank taken whole and every
    kind of refusal."""
    counts: Counter[str] = Counter()
    violations = [v for seed in range(300) for v in check_seed(seed, counts)]
    assert violations == []
    assert counts["station"] >= 50
    for code in ("NO_SEPARATING_PORTS", "NO_WAY_THROUGH", "MEMBERS_OPPOSED", "MEMBER_REVERSED"):
        assert counts[f"code:{code}"] >= 5, (code, counts)
    for outcome in (
        "read: accepted",
        "read: MEMBERS_OPPOSED",
        "read: MEMBER_REVERSED",
        "not read: undecided",
    ):
        assert counts[f"bypass: {outcome}"] >= 1, (outcome, counts)


def test_a_random_network_with_a_pump_returning_to_the_suction_tank() -> None:
    """``pump_group_random``'s seed 6417 (B1's second review): P0 draws through T1 off the
    suction tank R0, taken whole as S, and delivers into a tee T2; P2 runs from T2 back into R0,
    P3 from T2 on to the delivery tank R1. The loop out through P0 and back through P2 (or the
    reverse) leaves and returns at R0, so it gives no direction (D21, B1); P2's way R0 → P2 → T2
    → P3 → R1 passes it from discharge to suction, and it is named. Given a direction, the loop
    would read P0 and P2 both ways, and the finder would accept the station that the check's own
    reading refuses, an (s4) violation."""
    counts: Counter[str] = Counter()
    assert check_seed(6417, counts) == []
    assert counts["bypass: read: MEMBER_REVERSED"] == 1
    assert counts["code:MEMBER_REVERSED"] == 1


def _orifice_between(set_pressure: float) -> dict[str, Any]:
    """``relief_stations.series_between`` with an orifice plate (bore 50 mm) where RV1 was."""
    data = rs.series_between(set_pressure=set_pressure)
    data["components"] = [
        c
        if c["id"] != "RV1"
        else {
            "type": "orifice",
            "id": "RV1",
            "name": "RV1",
            "elevation": 0.0,
            "boreDiameter": 0.05,
            "ports": c["ports"],
        }
        for c in data["components"]
    ]
    return data


RELIEF_STATIONS: dict[str, tuple[dict[str, Any], str]] = {
    # a relief valve between series pumps, relieving and held shut
    "series_relieving": (rs.series_between(), "series"),
    "series_held_shut": (rs.series_between(set_pressure=500_000.0), "series"),
    "series_through_an_orifice": (_orifice_between(150_000.0), "series"),
    # a minimum-flow relief bypass inside a parallel station, at full and partial lift
    "bypass_full_lift": (rs.bypass_parallel(), "mixed"),
    "bypass_partial_lift": (rs.bypass_parallel(set_pressure=300_000.0), "mixed"),
    # the pumps at zero flow behind relief valves set above their shutoff head
    "deadheaded": (rs.deadheaded(2.0, 20.0, "relief"), "mixed"),
    "parallel_then_shut": (rs.parallel_then_closed(), "parallel"),
}


@pytest.mark.parametrize("name", sorted(RELIEF_STATIONS))
def test_relief_valves_and_orifice_plates_inside_stations_are_read(name: str) -> None:
    """A relief valve is a valve link with a result of its own (``reliefValveResults``, no
    ``valveResults`` entry) and an orifice plate a link of its own kind (``orificeResults``):
    the walks of reported losses and the flows at S and D read both, chains pass through them,
    and a duty at zero flow has no shares."""
    data, arrangement = RELIEF_STATIONS[name]
    record = _group(_case(data), ("P1", "P2"))
    assert record["outcome"] == "station", record
    assert record["arrangement"] == arrangement
    assert record["violations"] == []
    for members in (("P1",), ("P2",)):
        assert _group(_case(data), members)["violations"] == []


def test_different_boundaries_through_a_relief_valve_are_checked() -> None:
    """P1 delivers to RA through a relief valve, P2 to RB: the refusal names both reservoirs,
    where the members' own chains of pipes and two-port elements end."""
    record = _group(_case(rs.different_boundaries()), ("P1", "P2"))
    assert record["outcome"] == "refused"
    assert record["reasons"] == ["DIFFERENT_BOUNDARIES"]
    assert record["violations"] == []


def _refusal(case: Case, members: list[str]) -> NotAStationError:
    with pytest.raises(NotAStationError) as raised:
        find_station(case.project, case.built, members)
    return raised.value


def _falsified(error: NotAStationError, code: str, ids: list[str]) -> NotAStationError:
    issues = [
        i.model_copy(update={"component_ids": ids}) if i.code == code else i for i in error.issues
    ]
    return NotAStationError(issues)


def test_a_reversed_member_and_a_prv_inside_are_checked() -> None:
    def problems(case: Case, err: NotAStationError, found: Found) -> list[str]:
        return refusal_problems(
            case.project, case.built, case.graph, ["PA", "PB"], err, found, Counter()
        )

    reversed_ = _case(reversed_member())
    assert _group(reversed_, ("PA", "PB"))["violations"] == []
    reversal = _refusal(reversed_, ["PA", "PB"])
    assert {i.code for i in reversal.issues} == {"MEMBERS_OPPOSED"}
    found = second_station(reversed_.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert problems(reversed_, reversal, found) == []
    assert problems(reversed_, _falsified(reversal, "MEMBERS_OPPOSED", ["R1"]), found)
    assert problems(reversed_, _falsified(reversal, "MEMBERS_OPPOSED", ["PB"]), found)
    prv = _case(prv_in_leg())
    assert _group(prv, ("PA", "PB"))["violations"] == []
    error = _refusal(prv, ["PA", "PB"])
    assert {i.code for i in error.issues} == {"PRESSURE_CONTROL_INSIDE"}
    found = second_station(prv.graph, ["PA", "PB"])
    assert isinstance(found, Found)
    assert problems(prv, error, found) == []
    assert problems(prv, _falsified(error, "PRESSURE_CONTROL_INSIDE", ["T1"]), found)
    # the same refusal of a station whose PRV has failed open names a valve that sets nothing
    data = prv_in_leg()
    _component(data, "V1")["status"] = "failed_open"
    assert problems(_case(data), error, found)
    # and a refusal for a reversed member where every member faces one way does not hold
    assert problems(prv, NotAStationError([*error.issues, *reversal.issues]), found)


# --------------------------------------------------------------------------- falsified results


@dataclasses.dataclass
class Solved:
    case: Case
    station: Station
    found: Found
    curve: GroupCurve


def _solved(data: dict[str, Any], members: list[str]) -> Solved:
    case = _case(data)
    station = find_station(case.project, case.built, members)
    found = second_station(case.graph, members)
    assert isinstance(found, Found)
    curve = group_curve(case.project, members, num_points=NUM_POINTS)
    solved = Solved(case, station, found, curve)
    assert _station_problems(solved, station) == []
    assert _curve_problems(solved, curve) == []
    return solved


def _station_problems(solved: Solved, station: Station) -> list[str]:
    c = solved.case
    return station_problems(c.project, c.built, c.graph, station, solved.found)


def _curve_problems(
    solved: Solved, curve: GroupCurve, state: SolvedState | None = None
) -> list[str]:
    c = solved.case
    record = curve_problems(c.project, c.built, c.graph, state or c.state, solved.station, curve)
    return record.problems


def _letters(problems: list[str]) -> set[str]:
    return {p[:4] for p in problems}


def _with_member(curve: GroupCurve, index: int, **changes: Any) -> GroupCurve:
    assert curve.duty is not None
    members = list(curve.duty.members)
    members[index] = members[index].model_copy(update=changes)
    duty = curve.duty.model_copy(update={"members": members})
    return dataclasses.replace(curve, duty=duty)


def _with_point(curve: GroupCurve, index: int, **changes: Any) -> GroupCurve:
    points = list(curve.points)
    points[index] = points[index].model_copy(update=changes)
    return dataclasses.replace(curve, points=points)


def test_falsified_stations_are_caught() -> None:
    solved = _solved(_crane(_fixture("pumps_in_parallel")), ["PA", "PB"])
    station, graph = solved.station, solved.case.graph
    centre = next(n for n in graph.nodes[graph.label.index("T1:#center")])
    beyond = graph.nodes[graph.label.index("R1")]
    assert _letters(_station_problems(solved, dataclasses.replace(station, inlet=beyond))) == {
        "(s2)"
    }
    assert _station_problems(solved, dataclasses.replace(station, inlet=(centre,)))
    fewer = frozenset(sorted(station.interior_links)[1:])
    assert _letters(_station_problems(solved, dataclasses.replace(station, interior_links=fewer)))
    assert "(s3)" in _letters(
        _station_problems(solved, dataclasses.replace(station, interior_links=fewer))
    )
    conns = station.interior_connection_ids[1:]
    assert "(s3)" in _letters(
        _station_problems(solved, dataclasses.replace(station, interior_connection_ids=conns))
    )
    assert "(s4)" in _letters(
        _station_problems(solved, dataclasses.replace(station, arrangement="series"))
    )


def test_falsified_curves_are_caught() -> None:
    solved = _solved(_crane(_fixture("pumps_in_parallel")), ["PA", "PB"])
    curve = solved.curve
    assert curve.duty is not None
    assert curve.duty_check is not None
    pa = curve.duty.members[0]
    assert pa.route_head_loss is not None
    assert pa.route_head_loss > 0.1
    route = _with_member(curve, 0, route_head_loss=pa.route_head_loss + 1e-8)
    assert "(f) " in _letters(_curve_problems(solved, route))
    # a reported loss on PA's way that no longer adds up to its route loss
    state = solved.case.state.model_copy(deep=True)
    state.link_results["LA1"].head_loss += 1e-8
    walked = _curve_problems(solved, curve, state)
    assert any("the reported losses on its way" in p for p in walked), walked
    assert "(f) " in _letters(_curve_problems(solved, _with_member(curve, 1, share=0.5)))
    assert "(e) " in _letters(_curve_problems(solved, _with_member(curve, 1, flow=pa.flow)))
    duty = curve.duty.model_copy(update={"flow": curve.duty.flow * (1 + 1e-7)})
    assert "(e) " in _letters(_curve_problems(solved, dataclasses.replace(curve, duty=duty)))
    flowing = next(i for i, p in enumerate(curve.points) if p.flow and not p.is_duty)
    point = curve.points[flowing]
    assert point.flow is not None
    changed = _with_point(curve, flowing, flow=point.flow * (1 + 1e-6))
    assert "(g) " in _letters(_curve_problems(solved, changed))
    check = curve.duty_check.model_copy(update={"agrees": not curve.duty_check.agrees})
    flipped = dataclasses.replace(curve, duty_check=check)
    assert "(d) " in _letters(_curve_problems(solved, flipped))
    duty_point = next(i for i, p in enumerate(curve.points) if p.is_duty)
    moved = _with_point(curve, duty_point, head=curve.points[duty_point].head + 1e-9)
    assert "(h) " in _letters(_curve_problems(solved, moved))
    assert curve.head_range is not None
    wider = curve.head_range.model_copy(update={"max": curve.head_range.max + 1.0})
    assert "(h) " in _letters(_curve_problems(solved, dataclasses.replace(curve, head_range=wider)))


def test_a_falsified_series_interstage_loss_is_caught() -> None:
    solved = _solved(_fixture("pumps_in_series"), ["PA", "PB"])
    curve = solved.curve
    assert curve.duty is not None
    assert curve.duty.interstage_head_loss is not None
    assert solved.station.arrangement == "series"
    loss = curve.duty.interstage_head_loss
    duty = curve.duty.model_copy(update={"interstage_head_loss": loss + 1e-8})
    assert "(f) " in _letters(_curve_problems(solved, dataclasses.replace(curve, duty=duty)))
    state = solved.case.state.model_copy(deep=True)
    state.link_results["L2"].head_loss += 1e-8
    walked = _curve_problems(solved, curve, state)
    assert any("through the members to D" in p for p in walked), walked
    running = next(i for i, p in enumerate(curve.points) if p.flow and len(p.members) == 2)
    member = curve.points[running].members[0]
    members = [
        member.model_copy(update={"flow": member.flow * 1.001}),
        curve.points[running].members[1],
    ]
    assert "(g) " in _letters(_curve_problems(solved, _with_point(curve, running, members=members)))


# --------------------------------------------------------------------------- pumps held running


def _held_data(stem: str) -> dict[str, Any]:
    """A network of ``tests/unit/data/held_pumps`` (loose ends C, item 2): PU1 and PU2 in
    parallel between two tanks through ideal tees, on curves that rise above their shutoff
    heads."""
    path = API_ROOT / "tests" / "unit" / "data" / "held_pumps" / f"{stem}.json"
    data: dict[str, Any] = json.loads(path.read_text())["project"]
    return data


def _held_network(stem: str) -> Solved:
    return _solved(_held_data(stem), ["PU1", "PU2"])


def _duty_index(curve: GroupCurve) -> int:
    return next(i for i, p in enumerate(curve.points) if p.is_duty)


def test_a_member_held_within_its_curve_s_highest_point_is_counted_not_violated() -> None:
    """unit_parallel_51221 (CLAUDE.md D9 as of 1.6.5): at the duty's rise PU1 runs above its
    shutoff head + Htol, within its curve's highest point + Htol, and closed its head would be
    the rise (each member on legs of its own between ideal tees at S and D), within its shutoff
    head: its rule would re-open it, so it has no EPANET-consistent state, and the hold is
    counted and verified, not a violation."""
    solved = _held_network("parallel_51221")
    case, curve = solved.case, solved.curve
    point = curve.points[_duty_index(curve)]
    pu1 = point.members[0]
    data = case.built.pumps["PU1"]
    shutoff = data.curve.shutoff_head(pu1.speed)
    peak = data.curve.highest_point(pu1.speed)
    assert pu1.status == "running"
    assert pu1.head is not None
    assert peak is not None
    assert shutoff + HTOL < pu1.head <= peak.head + HTOL
    assert pu1.flow > 0.0
    assert point.head <= shutoff
    view = view_of(case.graph, solved.station)
    assert view is not None
    assert closed_head_is_rise(case.built, case.graph, view, "PU1")
    assert closed_head_is_rise(case.built, case.graph, view, "PU2")
    record = curve_problems(case.project, case.built, case.graph, case.state, solved.station, curve)
    assert record.problems == []
    counts = record.counts
    assert counts["held_above_shutoff"] == counts["held_above_shutoff: verified"] >= 1, counts
    assert not counts["held_above_shutoff: not verified"], counts
    note = next(n for n in record.notes if n.startswith("PU1 held running"))
    assert f"{point.head:.6g} m" in note
    assert "verified: closed, its head is the rise" in note
    # with a Crane tee at S the head across PU1 closed is not the rise: counted, not verified
    crane = _case(_crane(_held_data("parallel_51221")))
    station = find_station(crane.project, crane.built, ["PU1", "PU2"])
    crane_view = view_of(crane.graph, station)
    assert crane_view is not None
    assert not closed_head_is_rise(crane.built, crane.graph, crane_view, "PU1")
    rec = CurveRecord()
    assert _held(crane.built, crane.graph, crane_view, data, point.head, pu1, shutoff, rec) == []
    assert rec.counts["held_above_shutoff: not verified"] == 1, rec.counts
    # in series the next member, not D, lies beyond a member's discharge
    series = _case(_fixture("pumps_in_series"))
    series_view = view_of(series.graph, find_station(series.project, series.built, ["PA", "PB"]))
    assert series_view is not None
    assert not closed_head_is_rise(series.built, series.graph, series_view, "PA")


def test_a_member_beyond_the_exception_is_still_a_violation() -> None:
    """D9's exception and its limits: above its curve's highest point + Htol, at a reverse flow,
    speed-controlled, or held where, closed, its head (the rise) is above its shutoff head (its
    rule would keep it closed with nothing else changed: a consistent state), a running member
    above its shutoff head + Htol is a violation of (g)."""
    solved = _held_network("parallel_51221")
    case, curve = solved.case, solved.curve
    i = _duty_index(curve)
    pu1, pu2 = curve.points[i].members
    data = case.built.pumps["PU1"]
    peak = data.curve.highest_point(pu1.speed)
    assert peak is not None

    def g_problems(changed: GroupCurve, c: Case = case) -> list[str]:
        record = curve_problems(c.project, c.built, c.graph, c.state, solved.station, changed)
        return [p for p in record.problems if p.startswith("(g)") and "PU1 runs at a head" in p]

    above = pu1.model_copy(update={"head": peak.head + 2 * HTOL})
    found = g_problems(_with_point(curve, i, members=[above, pu2]))
    assert len(found) == 1
    assert "not held: above its curve's highest point" in found[0]
    within = pu1.model_copy(update={"head": peak.head + HTOL})
    assert g_problems(_with_point(curve, i, members=[within, pu2])) == []
    backward = pu1.model_copy(update={"flow": -1e-6})
    found = g_problems(_with_point(curve, i, members=[backward, pu2]))
    assert len(found) == 1
    assert "not held: at a reverse flow" in found[0]
    # the rise above PU1's shutoff head: closed, its head is the rise, and its rule keeps it closed
    shutoff = data.curve.shutoff_head(pu1.speed)
    risen = _with_point(curve, i, head=shutoff + 1e-3)
    found = g_problems(risen)
    assert len(found) == 1
    assert "a consistent state, where CLAUDE.md D9 holds none" in found[0]
    # the same point reported for a speed-controlled PU1 (at a limit: not regulating): never held
    project = _held_data("parallel_51221")
    _component(project, "PU1")["control"] = {"mode": "flow", "setpoint": 1e-3, "minSpeed": 0.3}
    controlled = Project.model_validate(project)
    built = build_network(controlled, fluid_properties(controlled.fluid))
    assert built.pumps["PU1"].control is not None
    found = g_problems(curve, Case(controlled, built, graph_of(built), case.state))
    assert len(found) == 1
    assert "not held: a speed-controlled pump" in found[0]


def test_a_disagreement_where_the_solve_holds_a_member_is_out_of_the_fraction() -> None:
    """unit_parallel_50647: the solve holds PU2 running above its shutoff head (the whole network
    has no EPANET-consistent state for it), and the station alone at the duty's rise keeps it
    closed (a consistent state there): another steady state by construction (D13), counted apart
    and left out of the fraction. A disagreement without such a member counts as before."""
    solved = _held_network("parallel_50647")
    case, curve = solved.case, solved.curve
    record = _group(case, ("PU1", "PU2"))
    assert record["violations"] == []
    counts = record["counts"]
    assert counts["converged_station"] == 1, counts
    assert counts["duty_disagrees_held"] == 1, counts
    assert "duty_disagrees" not in counts, counts
    assert any("the solve holds PU2 (head" in n for n in record["notes"]), record["notes"]
    assert violations_of([{"name": "unit_parallel_50647", "groups": [record]}]) == []
    assert curve.duty is not None
    assert curve.duty_check is not None
    assert not curve.duty_check.agrees
    i = _duty_index(curve)
    assert curve.points[i].members[1].status != "running"
    # /solve's PU2 above its curve's highest point is no hold: the disagreement counts
    pu2 = curve.duty.members[1]
    peak = case.built.pumps["PU2"].curve.highest_point(pu2.speed)
    assert peak is not None
    beyond = pu2.model_copy(update={"head": peak.head + 2 * HTOL})
    duty = curve.duty.model_copy(update={"members": [curve.duty.members[0], beyond]})
    rec = CurveRecord()
    _duty_check(case.built, dataclasses.replace(curve, duty=duty), rec)
    assert (rec.counts["duty_disagrees"], rec.counts["duty_disagrees_held"]) == (1, 0)
    # nor is a held member the station alone runs too: the disagreement lies elsewhere
    point = curve.points[i]
    running = point.members[1].model_copy(update={"status": "running"})
    alone = _with_point(curve, i, members=[point.members[0], running])
    rec = CurveRecord()
    _duty_check(case.built, alone, rec)
    assert (rec.counts["duty_disagrees"], rec.counts["duty_disagrees_held"]) == (1, 0)

    def fraction(**counts: int) -> list[str]:
        group = {"members": ["PA", "PB"], "violations": [], "counts": counts}
        return [v for v in violations_of([{"name": "n", "groups": [group]}]) if v[:4] == "(d) "]

    assert fraction(converged_station=30, duty_disagrees_held=1) == []
    assert fraction(converged_station=30, duty_disagrees=1)  # 1 of 30: above 2 %
    assert fraction(converged_station=60, duty_disagrees=1) == []  # 1 of 60
    # held disagreements leave the fraction with their stations: 1 of 40
    assert fraction(converged_station=60, duty_disagrees=1, duty_disagrees_held=20)


# --------------------------------------------------------------------------- the group system curve


def _system(solved: Solved) -> GroupCurve:
    curve = group_system_curve(solved.case.project, ["PA", "PB"], num_points=SYSTEM_POINTS)
    assert _system_problems(solved, curve) == []
    return curve


def _system_problems(solved: Solved, curve: GroupCurve, flow_max: float | None = None) -> list[str]:
    c = solved.case
    assert curve.duty is not None
    fm, _ = expected_flow_max(c.project, ["PA", "PB"], curve.duty.flow, solved.curve)
    return system_problems(
        curve,
        solved.station,
        flow_min=0.0,
        flow_max=fm if flow_max is None else flow_max,
        exact=False,
        num_points=SYSTEM_POINTS,
        label="(t1)",
        case=lambda: c.state,
    ).problems


def _with_system_point(curve: GroupCurve, index: int, **changes: Any) -> GroupCurve:
    points = list(curve.system_points)
    points[index] = points[index].model_copy(update=changes)
    return dataclasses.replace(curve, system_points=points)


@pytest.mark.parametrize("fixture", ["pumps_in_parallel", "crane", "pumps_in_series"])
def test_the_system_curve_checks_pass_on_the_reference_stations(fixture: str) -> None:
    data = _crane(_fixture("pumps_in_parallel")) if fixture == "crane" else _fixture(fixture)
    record = _group(_case(data), ("PA", "PB"))
    assert record["violations"] == []
    counts = record["counts"]
    assert (counts["system_curves"], counts["system_agrees"]) == (1, 1), counts
    assert counts["default_range: group curve"] == 1, counts
    assert counts["invariance_curves"] == 2, counts
    assert counts["invariance_points"] >= 2 * (SYSTEM_POINTS - 1), counts
    assert record["maxima"]["|H_sys(Q_st) - rise|, m"] < 1e-9


def test_a_prv_inside_refuses_the_group_curve_not_the_system_curve() -> None:
    record = _group(_case(prv_in_leg()), ("PA", "PB"))
    assert record["reasons"] == ["PRESSURE_CONTROL_INSIDE"]
    assert record["violations"] == []
    assert record["system_arrangement"] == "parallel"
    counts = record["counts"]
    assert counts["system_pressure_control_inside"] == 1, counts
    assert counts["default_range: duty"] == 1, counts
    assert counts["system_agrees"] == 1, counts


def test_every_member_off_takes_the_fallback_range() -> None:
    data = _fixture("pumps_in_parallel")
    for pid in ("PA", "PB"):
        _component(data, pid)["status"] = "off"
    record = _group(_case(data), ("PA", "PB"))
    assert record["violations"] == []
    assert record["counts"]["default_range: fallback"] == 1, record["counts"]


@pytest.mark.parametrize("fixture", ["pumps_in_parallel", "pumps_in_series"])
def test_each_pump_alone_is_its_own_station(fixture: str) -> None:
    case = _case(_fixture(fixture))
    for pump in ("PA", "PB"):
        record = check_one(case.project, case.built, case.graph, pump, lambda: case.state)
        assert record["violations"] == [], record
        assert record["outcome"] == "station"
        assert record["counts"]["one_compared"] == 1
        assert record["counts"]["one_points"] >= ONE_POINTS - 1


def test_a_station_delivering_to_an_assigned_flow_only() -> None:
    """``pumps_in_parallel`` delivering to an assigned-flow demand in place of R2: the outlet's
    side is disconnected at every forced flow but the demand's (and undetermined at it), so every
    point is not converged, naming the demand. The first build raised KeyError('T2') here (a 500
    at the endpoint): the outer loop's report on the disconnected part looked up the tee held
    closed inside the station among the system network's branches; held-closed links are now left
    out of that report."""
    data = _fixture("pumps_in_parallel")
    r2 = _component(data, "R2")
    r2.clear()
    r2.update(
        id="R2",
        name="Demand R2",
        elevation=20.0,
        type="assigned_flow",
        flow=0.05,
        ports=[{"id": "port_1", "nominalSize": 0.1016, "direction": "bidirectional"}],
    )
    for conn in data["connections"]:
        for end in ("from", "to"):
            if conn[f"{end}ComponentId"] == "R2":
                conn[f"{end}PortId"] = "port_1"
    case = _case(data)
    curve = group_system_curve(case.project, ["PA", "PB"], num_points=5)
    assert curve.system_points
    assert all(p.reason == "not_converged" and "'R2'" in p.message for p in curve.system_points)
    assert _group(case, ("PA", "PB"))["violations"] == []


def test_falsified_system_curves_are_caught() -> None:
    solved = _solved(_crane(_fixture("pumps_in_parallel")), ["PA", "PB"])
    curve = _system(solved)
    assert curve.duty is not None
    assert curve.flow_range is not None
    assert curve.system_duty_check is not None
    at = next(i for i, p in enumerate(curve.system_points) if p.is_duty)
    other = at + 1 if at + 1 < len(curve.system_points) else at - 1
    # a moved isDuty
    moved = _with_system_point(_with_system_point(curve, at, is_duty=False), other, is_duty=True)
    assert "(t1)" in _letters(_system_problems(solved, moved))
    # the duty point's rise perturbed: no longer the system duty check's
    head = curve.system_points[at].head
    assert head is not None
    perturbed = _with_system_point(curve, at, head=head + 1e-9)
    assert any("the duty point's" in p for p in _system_problems(solved, perturbed))
    # a range other than the default, and a grid flow moved by one unit in the last place
    wider = curve.flow_range.model_copy(update={"max": curve.flow_range.max * (1 + 1e-9)})
    assert _system_problems(solved, dataclasses.replace(curve, flow_range=wider))
    grid = 0 if at != 0 else 1
    flow = curve.system_points[grid].flow
    shifted = _with_system_point(curve, grid, flow=math.nextafter(flow, math.inf))
    assert any("even flows" in p for p in _system_problems(solved, shifted))
    # agreement flipped; a reason beside a rise; a pump's words in a message
    check = curve.system_duty_check.model_copy(update={"agrees": False})
    flipped = dataclasses.replace(curve, system_duty_check=check)
    assert any("recomputed" in p for p in _system_problems(solved, flipped))
    reason = _with_system_point(curve, grid, reason="beyond_limit")
    assert _system_problems(solved, reason)
    words = _with_system_point(
        curve,
        grid,
        head=None,
        converged=False,
        reason="beyond_limit",
        message="no steady state carries this flow: every way from the pump's discharge back",
    )
    assert any("a pump's words" in p for p in _system_problems(solved, words))


def test_a_disagreement_is_explained_only_by_a_rule() -> None:
    solved = _solved(_fixture("pumps_in_parallel"), ["PA", "PB"])
    curve = _system(solved)
    assert curve.duty is not None
    assert curve.system_duty_check is not None
    at = next(p for p in curve.system_points if p.is_duty)
    d13 = (
        "the rest of the network ... needs a rise of ... (more than 0.5 % or 0.01 m apart): the "
        "rest of the network has more than one steady state at this flow"
    )
    check = curve.system_duty_check.model_copy(
        update={"agrees": False, "head": curve.duty.head + 1.0, "message": d13}
    )
    away = dataclasses.replace(curve, system_duty_check=check)
    point = at.model_copy(update={"head": check.head})

    def problems(c: GroupCurve, duty: Any, state: SolvedState) -> tuple[list[str], CurveRecord]:
        rec = CurveRecord()
        return _system_duty_check(c, duty, point, "(t1)", rec, lambda: state), rec

    # a rise 1 m away at a flowing duty, with no control in series: a violation
    found, _ = problems(away, curve.duty, solved.case.state)
    assert any("disagrees" in p for p in found), found
    # the same at zero station flow: explained (D13), counted and listed
    zero = curve.duty.model_copy(update={"flow": 0.0})
    found, rec = problems(away, zero, solved.case.state)
    assert found == []
    assert rec.counts["system_disagrees: zero station flow"] == 1
    # the same with an active control valve carrying the station's whole flow: explained
    state = solved.case.state.model_copy(deep=True)
    fcv = _case(_with_fcv()).state.valve_results["FC"]
    assert fcv.state == "active"
    state.valve_results["V9"] = fcv.model_copy(update={"flow": curve.duty.flow})
    found, rec = problems(away, curve.duty, state)
    assert found == []
    assert rec.counts["system_disagrees: a control in series at its switch"] == 1
    # without D13's words, nothing explains it
    plain = check.model_copy(update={"message": "apart"})
    found, _ = problems(dataclasses.replace(curve, system_duty_check=plain), zero, state)
    assert found
    # the other message of a rise that disagrees holds D13's other words: explained the same
    another = check.model_copy(
        update={
            "message": "the rest of the network ..., solved from the case's own state, leaves "
            "the rise undetermined (...): the station alone sets the level there, so the solve's "
            "rise ... m is one of many; the group system curve's point is another steady state, "
            "found from another start, with a rise of ... m (more than 0.5 % or 0.01 m apart)"
        }
    )
    found, rec = problems(dataclasses.replace(curve, system_duty_check=another), zero, state)
    assert found == []
    assert rec.counts["system_disagrees: zero station flow"] == 1
    # D10's reason words beside a rise are not D13's (pumps-results-layout.md §9 A1): the message
    # of no rise, and the first start's without its other steady state, explain nothing
    for message in (
        "the rest of the network ... has no rise (no steady state carries this flow: every way "
        "from the station's outlet back ...), so the group system curve is not shown to pass "
        "through the duty",
        "the rest of the network ..., solved from the case's own state, leaves the rise "
        "undetermined (no steady state found that carries this flow: ...): the station alone "
        "sets the level there, so the solve's rise ... m is one of many (more than 0.5 % or "
        "0.01 m apart)",
    ):
        worded = check.model_copy(update={"message": message})
        found, _ = problems(dataclasses.replace(curve, system_duty_check=worded), zero, state)
        assert any("without D13's words" in p for p in found), (message, found)


def test_falsified_invariance_is_caught() -> None:
    solved = _solved(_crane(_fixture("pumps_in_parallel")), ["PA", "PB"])
    base = _system(solved)
    assert base.flow_range is not None
    off = edited_members(solved.case.project, ["PA", "PB"], "off")
    assert off is not None
    assert {c.status for c in off.components if isinstance(c, Pump)} == {"off"}
    other = group_system_curve(
        off, ["PA", "PB"], flow_min=0.0, flow_max=base.flow_range.max, num_points=SYSTEM_POINTS
    )
    clean = invariance_problems(base, other, "off", SYSTEM_POINTS)
    assert clean.problems == []
    assert clean.counts["invariance_points"] >= SYSTEM_POINTS - 1
    grid = next(i for i, p in enumerate(other.system_points) if not p.is_duty and p.head)
    head = other.system_points[grid].head
    assert head is not None
    nudged = _with_system_point(other, grid, head=math.nextafter(head, math.inf))
    assert "(t2)" in _letters(invariance_problems(base, nudged, "off", SYSTEM_POINTS).problems)
    worded = _with_system_point(other, grid, component_ids=["PA"])
    assert invariance_problems(base, worded, "off", SYSTEM_POINTS).problems
    speed = edited_members(solved.case.project, ["PA", "PB"], "speed")
    assert speed is not None
    speeds = {c.id: c.speed for c in speed.components if isinstance(c, Pump)}
    assert speeds == {"PA": 0.8, "PB": 0.8 * 0.85}


def _with_fcv() -> dict[str, Any]:
    """``pumps_in_parallel`` with an FCV of setpoint 0.03 m³/s on the delivery line L2: every
    way from a pump's discharge back to its suction passes it, so flows above 0.03 m³/s have no
    steady state (beyond_limit, the FCV named, in a valve's words)."""
    data = _fixture("pumps_in_parallel")
    leg = _connection(data, "L2")
    after = copy.deepcopy(leg)
    after.update(id="L3", fromComponentId="FC", fromPortId="outlet")
    leg.update(toComponentId="FC", toPortId="inlet")
    data["connections"].append(after)
    ports = [
        {"id": p, "nominalSize": 0.1016, "direction": "bidirectional"} for p in ("inlet", "outlet")
    ]
    data["components"].append(
        {
            "id": "FC",
            "name": "FCV FC",
            "elevation": 0.5,
            "ports": ports,
            "type": "valve",
            "valveType": "fcv",
            "status": "active",
            "setpoint": 0.03,
        }
    )
    return data


def test_an_fcv_in_series_at_its_setpoint_puts_the_duty_on_the_vertical_part() -> None:
    """With the FCV holding the station's flow at its setpoint, the rest has a steady state at
    every rise above the open valve's at that flow: the duty's point has no rise
    (valve_at_switch), and the duty's rise, above the open valve's, is one of them, so the check
    agrees on the curve's vertical part (open-defects-2.md §3 C2), counted apart."""
    record = _group(_case(_with_fcv()), ("PA", "PB"))
    assert record["violations"] == []
    counts = record["counts"]
    assert counts["system_agrees_vertical"] == 1, counts
    assert not any(k.startswith("system_disagrees: ") for k in counts), counts
    assert counts["point:beyond_limit"] >= 1, counts


def test_a_falsified_vertical_agreement_is_caught() -> None:
    """C2's rule recomputed from the duty's point: a flipped verdict, and a duty's rise moved to
    the other side of openHead by twice D6's allowance while the check still agrees, are
    violations; the same rise with the check disagreeing is explained and counted apart."""
    solved = _solved(_with_fcv(), ["PA", "PB"])
    curve = _system(solved)
    assert curve.duty is not None
    check = curve.system_duty_check
    assert check is not None
    assert (check.agrees, check.head) == (True, None)
    at = next(p for p in curve.system_points if p.is_duty)
    assert (at.reason, at.open_head_bound) == ("valve_at_switch", "lower")
    assert at.open_head is not None

    def problems(c: GroupCurve, duty: Any) -> tuple[list[str], CurveRecord]:
        rec = CurveRecord()
        return _system_duty_check(c, duty, at, "(t1)", rec, lambda: solved.case.state), rec

    flipped = dataclasses.replace(
        curve, system_duty_check=check.model_copy(update={"agrees": False})
    )
    found, _ = problems(flipped, curve.duty)
    assert any("recomputed True" in p for p in found), found
    allowance = max(DUTY_RTOL * abs(at.open_head), HEAD_FLOOR)
    below = curve.duty.model_copy(update={"head": at.open_head - 2.0 * allowance})
    found, _ = problems(curve, below)
    assert any("recomputed False" in p for p in found), found
    found, rec = problems(flipped, below)
    assert found == []
    assert rec.counts["system_disagrees: the rise on the other side of the vertical part"] == 1


def _beyond_the_range() -> dict[str, Any]:
    """The review of 2026-11-26 (AC-2): R1 (30 m) -> PU -> FCV V (setpoint 0.055 m³/s) -> R2
    (0 m), 10 m pipes of 0.2 m bore, PU on ``test_system_curve_reasons``' curve (its largest flow
    0.04 m³/s, so ``default_flow_max`` 1.2 × 0.04 = 0.048 m³/s). The FCV holds the pump at its
    setpoint, beyond the (t3) range [0, 0.048 m³/s]; there the rest has a steady state at every
    rise at or above the open valve's (valve_at_switch, C2's vertical part)."""
    comps = [
        reservoir("R1", level=30.0),
        reasons.pump(),
        reasons.valve("V", "fcv", setpoint=0.055),
        reservoir("R2", level=0.0),
    ]
    conns = [
        connection("L1", ("R1", "port_1"), ("PU", "suction"), length=10.0, diameter=0.2),
        connection("L2", ("PU", "discharge"), ("V", "inlet"), length=10.0, diameter=0.2),
        connection("L3", ("V", "outlet"), ("R2", "port_1"), length=10.0, diameter=0.2),
    ]
    library = [
        {"id": "C1", "name": "C1", "points": [{"flow": q, "head": h} for q, h in reasons.CURVE]}
    ]
    return project_dict(comps, conns, pump_library=library)


def test_a_duty_on_a_vertical_part_beyond_the_range_is_checked_at_its_own_point() -> None:
    """The API solves the duty's point whatever the range (``pump_groups.group_system_curve``)
    and agrees on its vertical part, head null, though the (t3) range does not reach the duty's
    flow. The check requests the same station's group system curve again on a range reaching
    it, takes its isDuty point (its duty this one) and recomputes C2's rule from it, counted
    apart: no violation (on d101793 the rule was recomputed without that point, False, a
    violation)."""
    case = _case(_beyond_the_range())
    flow_max = default_flow_max(case.built, "PU")
    assert case.state.pump_results["PU"].operating_flow > flow_max
    record = check_one(case.project, case.built, case.graph, "PU", lambda: case.state)
    assert record["violations"] == []
    counts = record["counts"]
    assert counts["duty_outside_range"] == 1, counts
    assert counts["duty_outside_range: its point requested again"] == 1, counts
    assert counts["system_agrees_vertical"] == 1, counts
    assert not any(k.startswith("system_disagrees: ") for k in counts), counts


@pytest.mark.parametrize(
    ("name", "valve"), [("psv_loop", "VS"), ("prv_closed_loop", "VR"), ("fcv_drain", "V1")]
)
def test_a_duty_above_a_control_kept_at_its_switch_is_explained(name: str, valve: str) -> None:
    """Where the duty's point keeps its rise with a control valve open at its switch, its
    vertical refused by the move engine (solver-limits.md §6.1 B2-5), a duty above that rise is
    evidence of the segment of rises the valve holds throttled: the check words it so ('a control
    at its switch: heads from the curve's up to at least the duty's hold') and does not agree,
    and the check counts it as explained once it confirms the valve, a PRV, PSV or FCV outside
    the station active in the case (``kept_switch``). fuzz_2970's shape (a PSV whose segment a
    check valve bounds: an over-claim on 1.6.6) and fuzz_2237's (a PRV whose true ray the engine
    refuses, a closed PRV with a forward head beside it), whose /system-curve duty points the
    review found changed, and the mirror (an FCV beside the pump whose heads lie below, a duty
    below them). A case state with the valve open explains nothing: a violation."""
    net = getattr(engine, name)()
    case = _case(net.model_dump(by_alias=True, mode="json"))
    record = check_one(case.project, case.built, case.graph, "PU", lambda: case.state)
    assert record["violations"] == []
    counts = record["counts"]
    assert counts["system_disagrees: a control kept at its switch, a segment to the duty"] == 1
    assert sum(k.startswith("system_disagrees: ") for k in counts) == 1, counts
    curve = group_system_curve(case.project, ["PU"])
    assert curve.duty is not None
    point = next(p for p in curve.system_points if p.is_duty)
    state = case.state.model_copy(deep=True)
    result = state.valve_results[valve]
    assert result.state == "active"
    state.valve_results[valve] = result.model_copy(update={"state": "open"})
    rec = CurveRecord()
    found = _system_duty_check(curve, curve.duty, point, "(t1)", rec, lambda: state)
    assert any("the system duty check disagrees" in p for p in found), found


def test_kept_words_that_point_the_wrong_way_are_caught() -> None:
    """The review's F9: fuzz_2970's shape, where the PSV VS kept at its switch carries the
    station's whole flow, so the older category 'a control in series at its switch' (``at_switch``)
    also fits it. A check worded as kept ('a control at its switch: heads from the curve's up to
    at least the duty's hold') that ``kept_switch`` does not confirm, here its way flipped to
    'down' with the duty above, is a violation; ``at_switch`` counted it as explained."""
    case = _case(engine.psv_loop().model_dump(by_alias=True, mode="json"))
    curve = group_system_curve(case.project, ["PU"])
    assert curve.duty is not None
    check = curve.system_duty_check
    assert check is not None
    assert "heads from the curve's up to at least the duty's hold" in check.message
    flipped = check.model_copy(update={"message": check.message.replace("'s up to", "'s down to")})
    point = next(p for p in curve.system_points if p.is_duty)
    rec = CurveRecord()
    found = _system_duty_check(
        dataclasses.replace(curve, system_duty_check=flipped),
        curve.duty,
        point,
        "(t1)",
        rec,
        lambda: case.state,
    )
    assert any("the system duty check disagrees" in p for p in found), (found, dict(rec.counts))


def test_kept_words_kept_switch_does_not_confirm_are_explained_by_no_other_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F9's rule for every later category: kept words ('a control at its switch: heads from the
    curve's up to at least the duty's hold') make a claim only ``kept_switch`` can confirm, so
    where it does not (here the way flipped), the check is a violation, whatever else might
    explain a disagreement. With the project given, ``warm_without_rise`` comes next; made to
    find no rise warm from the case (the stub), it counted the flipped words as explained (the
    integration of the review of B-engine's fixes)."""
    import tests.differential.pump_group_check as pgc

    case = _case(engine.psv_loop().model_dump(by_alias=True, mode="json"))
    curve = group_system_curve(case.project, ["PU"])
    assert curve.duty is not None
    check = curve.system_duty_check
    assert check is not None
    assert "heads from the curve's up to at least the duty's hold" in check.message
    flipped = check.model_copy(update={"message": check.message.replace("'s up to", "'s down to")})
    point = next(p for p in curve.system_points if p.is_duty)
    monkeypatch.setattr(pgc, "warm_without_rise", lambda *_: "a side closed off (stub)")
    rec = CurveRecord()
    found = _system_duty_check(
        dataclasses.replace(curve, system_duty_check=flipped),
        curve.duty,
        point,
        "(t1)",
        rec,
        lambda: case.state,
        case.project,
    )
    assert any("the system duty check disagrees" in p for p in found), (found, dict(rec.counts))
    # the words as solved stay explained by kept_switch, the stub never reached
    rec = CurveRecord()
    assert _system_duty_check(curve, curve.duty, point, "(t1)", rec, lambda: case.state) == []
    assert rec.counts["system_disagrees: a control kept at its switch, a segment to the duty"] == 1


def test_a_falsified_verdict_beyond_the_range_is_caught() -> None:
    """The same curve with its system duty check's verdict flipped: C2's rule, recomputed from
    the duty's point requested again, agrees, so the flipped verdict is a violation (on d101793
    it was counted as a disagreement without a rise, the duty's flow outside the range)."""
    case = _case(_beyond_the_range())
    flow_max = default_flow_max(case.built, "PU")
    curve = group_system_curve(
        case.project, ["PU"], flow_min=0.0, flow_max=flow_max, num_points=ONE_POINTS
    )
    check = curve.system_duty_check
    assert check is not None
    assert (check.agrees, check.head) == (True, None)
    assert not any(p.is_duty for p in curve.system_points)
    flipped = dataclasses.replace(
        curve, system_duty_check=check.model_copy(update={"agrees": False})
    )
    station = find_station(case.project, case.built, ["PU"])
    found = system_problems(
        flipped,
        station,
        flow_min=0.0,
        flow_max=flow_max,
        exact=True,
        num_points=ONE_POINTS,
        label="(t3) PU alone:",
        case=lambda: case.state,
        project=case.project,
    )
    assert any("agrees False, recomputed True" in p for p in found.problems), found.problems
    assert found.counts["duty_outside_range: its point requested again"] == 1, found.counts


def test_falsified_one_member_curves_are_caught() -> None:
    case = _case(_with_fcv())
    record = check_one(case.project, case.built, case.graph, "PA", lambda: case.state)
    assert record["violations"] == []
    station = find_station(case.project, case.built, ["PA"])
    assert one_station_problems(case.built, "PA", station) == []
    for wrong in (
        dataclasses.replace(station, arrangement="series"),
        dataclasses.replace(station, inlet_port=station.outlet_port),
        dataclasses.replace(station, interior_connection_ids=("L1",)),
    ):
        assert "(t3)" in _letters(one_station_problems(case.built, "PA", wrong))
    fm = default_flow_max(case.built, "PA")
    one = group_system_curve(case.project, ["PA"], flow_min=0.0, flow_max=fm, num_points=ONE_POINTS)
    own = system_curve(case.project, "PA", flow_min=0.0, flow_max=fm, num_points=ONE_POINTS)
    clean = one_member_problems("PA", one, own)
    assert clean.problems == []
    assert clean.counts["one_point:beyond_limit"] >= 1
    assert clean.counts["one_messages"] >= 1
    risen = next(i for i, p in enumerate(one.system_points) if p.head and not p.is_duty)
    head = one.system_points[risen].head
    assert head is not None
    nudged = _with_system_point(one, risen, head=math.nextafter(head, -math.inf))
    assert "(t3)" in _letters(one_member_problems("PA", nudged, own).problems)
    beyond = next(i for i, p in enumerate(one.system_points) if p.reason == "beyond_limit")
    point = one.system_points[beyond]
    assert "FCV 'FC'" in point.message
    assert "its inlet" in point.message
    changes: list[dict[str, Any]] = [
        {"component_ids": []},
        {"limit_flow": 0.031},
        {"starts_tried": ["initial"]},
        {"message": point.message.replace("its inlet", "its suction")},
        {"message": point.message.replace("FCV passes", "valve passes")},
    ]
    for change in changes:
        falsified = _with_system_point(one, beyond, **change)
        assert "(t3)" in _letters(one_member_problems("PA", falsified, own).problems), change


def test_the_pump_s_words_are_mapped_and_a_valve_s_are_not() -> None:
    assert (
        in_station_words("every way from the pump's discharge back to its suction")
        == "every way from the station's outlet back to its inlet"
    )
    assert (
        in_station_words("at zero flow the head across the pump is undetermined")
        == "at zero flow the rise across the station is undetermined"
    )
    for kept in (
        "a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is "
        "above its setting",
        "PSV 'PSV2' has its inlet at its setting",
        "passes pump 'PU2', which passes no flow that way (a pump passes no reverse flow, nor any "
        "flow against more than its shutoff head)",
    ):
        assert in_station_words(kept) == kept


# --------------------------------------------------------------------------- along a bypass (B1)


def _port(port: Any) -> str:
    return port.component_id if port.port_id is None else f"{port.component_id}:{port.port_id}"


_READ = "read: accepted"
BYPASS_LAYOUTS: dict[str, tuple[dict[str, Any], tuple[str, ...], Any, str]] = {
    # CS-5: n pumps between two headers with a bypass inside (relief, open gate or check valve)
    **{
        f"headers_{n}_{kind}_{'_'.join(rev) or 'none'}_reversed": (
            bs.headers(n, kind, rev),
            tuple(f"P{i}" for i in range(1, n + 1)),
            outcome,
            read,
        )
        for kind in ("relief", "pipe", "check")
        for n, rev, outcome, read in (
            (2, (), ("TS1:run_inlet", "TDB:run_outlet"), _READ),
            (2, ("P2",), [("MEMBERS_OPPOSED", ["P1", "P2"])], "read: MEMBERS_OPPOSED"),
            (2, ("P1", "P2"), ("TDB:run_outlet", "TS1:run_inlet"), _READ),
            (3, ("P3",), [("MEMBER_REVERSED", ["P3"])], "read: MEMBER_REVERSED"),
            (3, ("P2", "P3"), [("MEMBER_REVERSED", ["P1"])], "read: MEMBER_REVERSED"),
            (4, ("P2",), [("MEMBER_REVERSED", ["P2"])], "read: MEMBER_REVERSED"),
        )
    },
    # the reference case PG12's network: the flow runs back through the bypass at 60 m
    "pg12_20": (bs.pg12(20.0), ("P1", "P2"), ("TS1:run_inlet", "TD2:run_outlet"), _READ),
    "pg12_60": (bs.pg12(60.0), ("P1", "P2"), ("TS1:run_inlet", "TD2:run_outlet"), _READ),
    "pg12_p2_reversed": (
        bs.pg12(20.0, ("P2",)),
        ("P1", "P2"),
        [("MEMBERS_OPPOSED", ["P1", "P2"])],
        "read: MEMBERS_OPPOSED",
    ),
    "pg12_three_p2_p3_reversed": (
        bs.pg12_three(20.0, ("P2", "P3")),
        ("P1", "P2", "P3"),
        [("MEMBER_REVERSED", ["P1"])],
        "read: MEMBER_REVERSED",
    ),
    "bypass_parallel_60": (
        rs.bypass_parallel(60.0),
        ("P1", "P2"),
        ("TS1:run_inlet", "TD2:run_outlet"),
        _READ,
    ),
    # two routes round the pumps: the strict condition, nothing read, S by the finder's order
    **{
        f"two_bypasses_{'_'.join(rev) or 'none'}_reversed": (
            bs.two_bypasses(rev),
            ("P1", "P2", "P3"),
            ("TS1:run_inlet", "TDB:run_outlet"),
            "not read: undecided",
        )
        for rev in ((), ("P1",), ("P2",))
    },
    **{
        f"pg12_two_routes_{level:g}": (
            bs.pg12_two_routes(level),
            ("P1", "P2"),
            ("TS1:run_inlet", "TD2:run_outlet"),
            "not read: undecided",
        )
        for level in (20.0, 60.0)
    },
}
"""Stations whose S's part is D's (``tests/unit/bypass_stations.py``, CLAUDE.md D21 1.6.4,
loose ends B1): the members, what ``find_station`` gives (S and D, or the refusal's (code, ids))
and how this module's oracle reads them (``bypass_outcome``)."""


@pytest.mark.parametrize("name", sorted(BYPASS_LAYOUTS))
def test_bypass_stations_are_read_along_the_bypass(name: str) -> None:
    """Each layout's outcome pinned, the whole group checked (curves too) with no violation, and
    its reading along the bypass by the check's own oracle."""
    data, members, expected, read = BYPASS_LAYOUTS[name]
    case = _case(data)
    if isinstance(expected, list):
        refusal = _refusal(case, list(members))
        assert [(i.code, i.component_ids) for i in refusal.issues] == expected
    else:
        st = find_station(case.project, case.built, list(members))
        assert (_port(st.inlet_port), _port(st.outlet_port)) == expected
        assert st.bypass
        assert st.arrangement == "mixed"
        assert st.oriented == (read == _READ)
    record = _group(case, members)
    assert record["violations"] == []
    assert record["bypass"] == read


def test_a_read_station_with_s_on_the_discharge_side_is_caught() -> None:
    """Falsified: a station read along its bypass (PG12 at 60 m, its flow running back through
    the bypass) reported with S and D swapped, as 1.6.3's duty's flow set them."""
    solved = _solved(bs.pg12(60.0), ["P1", "P2"])
    assert solved.station.oriented
    swapped = solved.station.swapped()
    assert "(s4)" in _letters(_station_problems(solved, swapped))
    assert "(s4)" in _letters(
        _station_problems(solved, dataclasses.replace(solved.station, oriented=False))
    )
    assert "(s4)" in _letters(
        _station_problems(solved, dataclasses.replace(solved.station, bypass=False))
    )
    # the group curve's station swapped by the duty's flow, as on 1.6.3
    assert "(s3)" in _letters(
        _curve_problems(solved, dataclasses.replace(solved.curve, station=swapped))
    )
    # and the edited case's group system curve oriented the other way
    base = group_system_curve(solved.case.project, ["P1", "P2"], num_points=SYSTEM_POINTS)
    assert base.station == solved.station
    assert base.duty is not None
    assert base.duty.flow < 0.0
    flipped = dataclasses.replace(base, station=swapped)
    assert invariance_problems(base, flipped, "off", SYSTEM_POINTS, read=False).problems == []
    assert invariance_problems(base, flipped, "off", SYSTEM_POINTS, read=True).problems


def test_a_reversal_that_names_a_member_facing_s_to_d_is_caught() -> None:
    """Falsified: CS-5's three pumps with P3 piped backwards refused as MEMBER_REVERSED naming
    P1, which faces S -> D, or as MEMBERS_OPPOSED."""
    case = _case(bs.headers(3, "relief", ("P3",)))
    members = ["P1", "P2", "P3"]
    refusal = _refusal(case, members)
    found = second_station(case.graph, members)
    assert isinstance(found, Found)

    def problems(err: NotAStationError) -> list[str]:
        return refusal_problems(
            case.project, case.built, case.graph, members, err, found, Counter()
        )

    assert problems(refusal) == []
    assert "(s5)" in _letters(problems(_falsified(refusal, "MEMBER_REVERSED", ["P1"])))
    assert "(s5)" in _letters(problems(_falsified(refusal, "MEMBER_REVERSED", ["P2", "P3"])))
    opposed = NotAStationError(
        [i.model_copy(update={"code": "MEMBERS_OPPOSED"}) for i in refusal.issues]
    )
    assert "(s5)" in _letters(problems(opposed))


def test_a_two_bypass_station_reported_as_read_is_caught() -> None:
    """Falsified: the two-bypass station (the strict condition: not read) reported oriented, or
    refused for a reversed member; its group curve may be swapped by the duty's flow."""
    members = ["P1", "P2", "P3"]
    case = _case(bs.two_bypasses(("P1",)))
    station = find_station(case.project, case.built, members)
    found = second_station(case.graph, members)
    assert isinstance(found, Found)
    assert not station.oriented
    view = view_of(case.graph, station)
    assert view is not None
    reading = bypass_reading(case.graph, view, members)
    assert reading is not None
    assert reading.undecided
    assert station_problems(case.project, case.built, case.graph, station, found) == []
    oriented = dataclasses.replace(station, oriented=True)
    assert "(s4)" in _letters(
        station_problems(case.project, case.built, case.graph, oriented, found)
    )
    reversal = _refusal(_case(bs.headers(3, "relief", ("P1",))), members)
    assert [i.code for i in reversal.issues] == ["MEMBER_REVERSED"]
    assert "(s5)" in _letters(
        refusal_problems(case.project, case.built, case.graph, members, reversal, found, Counter())
    )
    curve = group_curve(case.project, members, num_points=NUM_POINTS)
    record = curve_problems(case.project, case.built, case.graph, case.state, station, curve)
    assert record.problems == []
    assert record.counts["swapped"] == (curve.station != station)


@pytest.mark.parametrize(
    "data",
    [
        bs.headers(2, "relief"),
        bs.headers(2, "relief", ("P2",)),
        bs.headers(3, "check", ("P3",)),
        bs.headers(3, "pipe", ("P1", "P2", "P3")),
    ],
    ids=["none_reversed", "p2_of_two", "p3_of_three", "all_reversed"],
)
def test_a_finder_that_skips_the_bypass_reading_is_caught(
    data: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Falsified: ``find_station`` with its bypass reading skipped (1.6.3's rule: the station
    unoriented, S by the finder's order, no reversal refused) breaks (s4) on CS-5, where the
    check reads the members along the bypass."""
    members = tuple(c["id"] for c in data["components"] if c["type"] == "pump")
    case = _case(data)
    assert _group(case, members)["violations"] == []
    monkeypatch.setattr(pump_groups, "_bypass_reading", lambda *args, **kwargs: None)
    record = _group(case, members)
    assert record["outcome"] == "station"
    assert "(s4)" in _letters(record["violations"])


def test_the_separators_and_excursions_of_a_bypass() -> None:
    """The strict condition's parts on CS-5's two headers with the bypass, and on the two-bypass
    layout, against the layout itself: along the piping that joins S to D (TS1, TS2, the bypass,
    TDB) every vertex separates S from D, so no excursion is undecided; with the second bypass
    the piping runs by two routes between K and TDB, and P2's and P3's ends lie strictly inside
    that bead."""
    for data, undecided in ((bs.headers(3, "pipe"), False), (bs.two_bypasses(), True)):
        case = _case(data)
        members = ["P1", "P2", "P3"]
        station = find_station(case.project, case.built, members)
        view = view_of(case.graph, station)
        assert view is not None
        st = structure(case.graph, view, members)
        assert st.part[view.s] == st.part[view.d]
        piping = _piping(case.graph, view, st, members)
        seps = separators(piping, view.s, view.d)
        labels = {case.graph.label[v] for v in seps}
        assert {"TS1:run_inlet", "TDB:run_outlet"} <= labels
        ends = {m: tuple(case.graph.label[v] for v in case.graph.pump_ends[m]) for m in members}
        found = {
            (case.graph.label[x], case.graph.label[y], passed)
            for x, y, passed in excursions(case.graph, st, members, st.part[view.s])
        }
        # each pump is a one-member excursion, from its suction's tee port to its discharge's
        assert {(ends[m][0], ends[m][1], ((m, True),)) for m in members} <= found
        assert {(ends[m][1], ends[m][0], ((m, False),)) for m in members} <= found
        inside = {
            m
            for m in members
            if (side := inside_a_bead(case.graph.pump_ends[m][0], seps)) is not None
            and side == inside_a_bead(case.graph.pump_ends[m][1], seps)
        }
        assert inside == ({"P2", "P3"} if undecided else set())
        reading = bypass_reading(case.graph, view, members)
        assert reading is not None
        assert reading.undecided == undecided
        if not undecided:
            assert reading.forward == {"P1", "P2", "P3"}
            assert reading.backward == set()
            assert 1 <= reading.ways < 100


@pytest.mark.parametrize(
    ("network", "bound"),
    [
        ("test_system_curve_closed_at_limit:_floor_at_the_limit", "both"),
        ("test_system_curve_bounds:_overflow", "upper"),
        ("test_system_curve_bounds:_supply", "upper"),
    ],
)
def test_a_duty_on_a_floor_s_vertical_or_where_any_rise_holds_agrees(
    network: str, bound: str
) -> None:
    """docs/proposals/solver-limits.md §6.2 (B1-3, B1-4): the skeptics' network H2, a floor
    equal to the limit where any rise holds ('both'), and an overflow check valve beside a fixed
    demand or a check valve keeping a fixed supply from draining, the floor's vertical ('upper'):
    the case's duty lies on the vertical part, the check agrees with no rise, and the harness's
    ``on_vertical`` agrees with it, no violation. On 1.6.6 each kept one rise and disagreed (the
    station alone sets the level there)."""
    module, name = network.split(":")
    net = getattr(importlib.import_module(f"tests.unit.{module}"), name)()
    case = _case(net.model_dump(by_alias=True, mode="json"))
    record = check_one(case.project, case.built, case.graph, "PU", lambda: case.state)
    assert record["violations"] == [], record
    counts = record["counts"]
    assert counts["system_agrees_vertical"] == 1, counts
    assert not any(k.startswith("system_disagrees: ") for k in counts), counts
    curve = group_system_curve(case.project, ["PU"])
    [point] = [p for p in curve.system_points if p.is_duty]
    assert point.open_head_bound == bound
