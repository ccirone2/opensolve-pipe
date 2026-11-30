"""Pump stations with a bypass inside, a way between the station's inlet and outlet that passes
no pump (CLAUDE.md D21; loose ends B1, METHOD_VERSION 1.6.4), as API JSON dicts. Test helper,
also used by ``tests/fixtures/pump_groups_input.py``.

Built from ``relief_stations``' parts: every pump has its ``CURVE`` (shutoff head 45 m) at full
speed, every tee is ideal, the fluid is the helpers' custom liquid (998 kg/m³, 1 mPa·s) and every
pipe the helpers' custom pipe (roughness 4.5e-5 m), with no fittings. A pump "piped backwards" has
its suction and discharge swapped in its connections (``reverse_pump``)."""

import copy
import itertools
from typing import Any

from .helpers import connection, reservoir, tee
from .relief_stations import (
    D_MAIN,
    D_RELIEF,
    _project,
    _two_ports,
    bypass_parallel,
    gate,
    pump,
    relief,
)

D_BYPASS = 0.0525
"""m: the bore of PG12's bypass pipes, LB and LC (the reference case PG12,
tests/reference/test_pump_groups.py)."""


def check_valve(cid: str) -> dict[str, Any]:
    """A check valve, open from its inlet to its outlet."""
    return {
        "type": "valve",
        "valveType": "check",
        "id": cid,
        "name": cid,
        "elevation": 0.0,
        "ports": _two_ports(("inlet", "outlet"), 0.05),
    }


def reverse_pump(data: dict[str, Any], *pump_ids: str) -> dict[str, Any]:
    """A copy of the project with each pump of ``pump_ids`` piped backwards: its two ports
    swapped in its connections."""
    data = copy.deepcopy(data)
    swap = {"suction": "discharge", "discharge": "suction"}
    for conn in data["connections"]:
        for end in ("from", "to"):
            if conn[f"{end}ComponentId"] in pump_ids:
                conn[f"{end}PortId"] = swap[conn[f"{end}PortId"]]
    return data


def split(
    data: dict[str, Any], conn_id: str, comp: dict[str, Any], a: str, b: str, *, halve: bool = False
) -> None:
    """Insert ``comp`` into connection ``conn_id`` (from → comp:a, comp:b → to; the second
    connection ``conn_id`` + 'x'); with ``halve``, each of the two keeps half its pipe's length."""
    data["components"].append(comp)
    conn = next(c for c in data["connections"] if c["id"] == conn_id)
    tail = copy.deepcopy(conn)
    tail["id"] = f"{conn_id}x"
    conn["toComponentId"], conn["toPortId"] = comp["id"], a
    tail["fromComponentId"], tail["fromPortId"] = comp["id"], b
    if halve:
        for c in (conn, tail):
            for pipe in c["piping"]["pipes"]:
                pipe["length"] /= 2
    data["connections"].append(tail)


def headers(
    n: int, bypass: str = "relief", reversed_: tuple[str, ...] = (), *, r2_level: float = 20.0
) -> dict[str, Any]:
    """CS-5's station: n pumps P1..Pn between a suction header and a discharge header, with a
    bypass inside from the discharge header back to the suction header. R1 (2 m) → 5 m →
    TS1.run_inlet; TSi.run_outlet → TS(i+1).run_inlet (LSi), TSi.branch → Pi (LPis); P1 →
    TD1.run_inlet, Pi → TD(i−1).branch for i ≥ 2 (LPid); TD1 → … → TD(n−1) → TDB along the runs
    (LDTDi); TDB.run_outlet → 50 m → R2. The bypass RV1 joins TDB.branch and TSn.run_outlet
    through 3 m legs LB1 and LB2 of D_RELIEF: ``bypass`` 'relief' (RV1 set at 150 kPa, from TDB
    back to TSn), 'pipe' (an open gate valve, likewise) or 'check' (a check valve from TSn to
    TDB). Each pump of ``reversed_`` is piped backwards."""
    comps = [reservoir("R1", level=2.0), reservoir("R2", level=r2_level)]
    conns = []
    for i in range(1, n + 1):
        comps += [tee(f"TS{i}"), pump(f"P{i}")]
    comps += [tee(f"TD{i}") for i in range(1, n)] + [tee("TDB")]
    comps.append(
        relief("RV1", 150_000.0)
        if bypass == "relief"
        else gate("RV1", status="active")
        if bypass == "pipe"
        else check_valve("RV1")
    )
    conns.append(
        connection("L1", ("R1", "port_1"), ("TS1", "run_inlet"), length=5.0, diameter=D_MAIN)
    )
    for i in range(1, n):
        conns.append(
            connection(
                f"LS{i}",
                (f"TS{i}", "run_outlet"),
                (f"TS{i + 1}", "run_inlet"),
                length=5.0,
                diameter=D_MAIN,
            )
        )
    for i in range(1, n + 1):
        if n == 1:
            to = ("TDB", "run_inlet")
        elif i == 1:
            to = ("TD1", "run_inlet")
        else:
            to = (f"TD{i - 1}", "branch")
        conns += [
            connection(
                f"LP{i}s", (f"TS{i}", "branch"), (f"P{i}", "suction"), length=5.0, diameter=D_MAIN
            ),
            connection(f"LP{i}d", (f"P{i}", "discharge"), to, length=5.0, diameter=D_MAIN),
        ]
    chain = [f"TD{i}" for i in range(1, n)] + ["TDB"]
    for x, y in itertools.pairwise(chain):
        conns.append(
            connection(f"LD{x}", (x, "run_outlet"), (y, "run_inlet"), length=5.0, diameter=D_MAIN)
        )
    first, last = (("TDB", "branch"), (f"TS{n}", "run_outlet"))
    if bypass == "check":
        first, last = last, first
    conns += [
        connection("LB1", first, ("RV1", "inlet"), length=3.0, diameter=D_RELIEF),
        connection("LB2", ("RV1", "outlet"), last, length=3.0, diameter=D_RELIEF),
        connection("LOUT", ("TDB", "run_outlet"), ("R2", "port_1"), length=50.0, diameter=D_MAIN),
    ]
    return reverse_pump(_project(comps, conns), *reversed_)


def two_bypasses(reversed_: tuple[str, ...] = ()) -> dict[str, Any]:
    """``headers(3)`` with a second bypass inside: a check valve CVX from a tee K on LS1 (between
    TS1 and TS2) to a tee J on LDTD2 (between TD2 and TDB), through 3 m legs of D_RELIEF. The
    piping that joins the headers then runs by two routes between K and TDB, and P2's and P3's
    ends lie strictly inside that loop, so the pumps' directions are not read (B1's strict
    condition): S is the port the duty's flow enters."""
    data = headers(3)
    split(data, "LS1", tee("K"), "run_inlet", "run_outlet")
    split(data, "LDTD2", tee("J"), "run_inlet", "run_outlet")
    data["components"].append(check_valve("CVX"))
    data["connections"] += [
        connection("LK", ("K", "branch"), ("CVX", "inlet"), length=3.0, diameter=D_RELIEF),
        connection("LJ", ("CVX", "outlet"), ("J", "branch"), length=3.0, diameter=D_RELIEF),
    ]
    return reverse_pump(data, *reversed_)


def pg12(
    r2_level: float, reversed_: tuple[str, ...] = (), *, bypass: str = "pipe"
) -> dict[str, Any]:
    """The reference case PG12's network (``bypass_parallel``'s layout): R1 (2 m) → L1 →
    TS1.run_inlet; TS1.run_outlet → L2 → TS2.run_inlet; TS1.branch → L3 → P1; TS2.run_outlet →
    L4 → P2; P1 → L6 → TD1.run_inlet; P2 → L7 → TD1.branch; TD1.run_outlet → L8 → TD2.run_inlet;
    TD2.run_outlet → L10 (50 m) → R2, every other pipe 5 m of D_MAIN. The bypass from TD2.branch
    to TS2.branch: ``bypass`` 'pipe', the pipe LB (40 m of D_BYPASS); 'relief', RV1 set at
    150 kPa with its legs L9 and L5 (``bypass_parallel`` itself). Each pump of ``reversed_`` is
    piped backwards."""
    data = bypass_parallel(r2_level)
    if bypass == "pipe":
        data["components"] = [c for c in data["components"] if c["id"] != "RV1"]
        data["connections"] = [c for c in data["connections"] if c["id"] not in ("L5", "L9")]
        data["connections"].append(
            connection("LB", ("TD2", "branch"), ("TS2", "branch"), length=40.0, diameter=D_BYPASS)
        )
    return reverse_pump(data, *reversed_)


def pg12_three(
    r2_level: float, reversed_: tuple[str, ...] = (), *, bypass: str = "pipe"
) -> dict[str, Any]:
    """``pg12`` with a third pump: L2 split at its midpoint by an ideal tee TS3 (2.5 m + 2.5 m)
    and L8 by TD3, and P3 from TS3.branch (L11, 5 m) to TD3.branch (L12, 5 m)."""
    data = pg12(r2_level, bypass=bypass)
    split(data, "L2", tee("TS3"), "run_inlet", "run_outlet", halve=True)
    split(data, "L8", tee("TD3"), "run_inlet", "run_outlet", halve=True)
    data["components"].append(pump("P3"))
    data["connections"] += [
        connection("L11", ("TS3", "branch"), ("P3", "suction"), length=5.0, diameter=D_MAIN),
        connection("L12", ("P3", "discharge"), ("TD3", "branch"), length=5.0, diameter=D_MAIN),
    ]
    return reverse_pump(data, *reversed_)


def pg12_two_routes(r2_level: float, reversed_: tuple[str, ...] = ()) -> dict[str, Any]:
    """PG12d: ``pg12`` with L2 split by an ideal tee TSX (2.5 m + 2.5 m) and L8 by TDX, and a
    second bypass LC (40 m of D_BYPASS) from TSX.branch to TDX.branch: the pump-free piping runs
    by two routes between TSX and TD2, and P2's ends lie strictly inside that loop, so the pumps'
    directions are not read (B1's strict condition)."""
    data = pg12(r2_level)
    split(data, "L2", tee("TSX"), "run_inlet", "run_outlet", halve=True)
    split(data, "L8", tee("TDX"), "run_inlet", "run_outlet", halve=True)
    data["connections"].append(
        connection("LC", ("TSX", "branch"), ("TDX", "branch"), length=40.0, diameter=D_BYPASS)
    )
    return reverse_pump(data, *reversed_)
