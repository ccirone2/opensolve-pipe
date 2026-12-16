"""Small builders for test projects (API JSON dicts validated into ``Project``)."""

from collections.abc import Sequence
from typing import Any

from opensolve_pipe.models.project import Project
from tests.reference.case_format import connect as _connect
from tests.reference.case_format import custom_pipe as _case_pipe
from tests.reference.case_format import flow_coefficient as _flow_coefficient
from tests.reference.case_format import isolation_valve as _isolation_valve
from tests.reference.case_format import plug as _case_plug
from tests.reference.case_format import reservoir as _case_reservoir

Port = tuple[str, str]  # (componentId, portId)


def _ports(ids: Sequence[str], size: float = 0.1) -> list[dict[str, Any]]:
    return [{"id": p, "nominalSize": size} for p in ids]


def reservoir(
    cid: str,
    *,
    elevation: float = 0.0,
    level: float = 10.0,
    surface_pressure: float = 0.0,
    ports: Sequence[str] = ("port_1",),
    port_elevation: float | None = None,
) -> dict[str, Any]:
    port_list = _ports(ports)
    if port_elevation is not None:
        for port in port_list:
            port["elevation"] = port_elevation
    return {
        "type": "reservoir",
        "id": cid,
        "name": cid,
        "elevation": elevation,
        "liquidLevel": level,
        "surfacePressure": surface_pressure,
        "ports": port_list,
    }


def reference_node(cid: str, *, pressure: float, elevation: float = 0.0) -> dict[str, Any]:
    return {
        "type": "reference_node",
        "referenceType": "ideal",
        "id": cid,
        "name": cid,
        "elevation": elevation,
        "pressure": pressure,
        "ports": _ports(["port_1"]),
    }


def plug(cid: str, *, elevation: float = 0.0) -> dict[str, Any]:
    return {
        "type": "plug",
        "id": cid,
        "name": cid,
        "elevation": elevation,
        "ports": _ports(["port_1"]),
    }


def assigned_flow(cid: str, flow: float, *, elevation: float = 0.0) -> dict[str, Any]:
    """Assigned-flow node: ``flow`` m³/s leaves the network at its port (negative: enters)."""
    return {
        "type": "assigned_flow",
        "id": cid,
        "name": cid,
        "elevation": elevation,
        "flow": flow,
        "ports": _ports(["port_1"]),
    }


def tee(cid: str, *, elevation: float = 0.0, loss_model: str = "ideal") -> dict[str, Any]:
    return {
        "type": "branch",
        "branchType": "tee",
        "id": cid,
        "name": cid,
        "elevation": elevation,
        "lossModel": loss_model,
        "ports": _ports(["run_inlet", "run_outlet", "branch"]),
    }


def custom_pipe(length: float, diameter: float, roughness: float) -> dict[str, Any]:
    return {
        "materialId": "custom",
        "length": length,
        "innerDiameter": diameter,
        "roughness": roughness,
    }


def connection(
    cid: str,
    a: Port,
    b: Port,
    *,
    length: float = 100.0,
    diameter: float = 0.1,
    roughness: float = 4.5e-5,
    pipes: list[dict[str, Any]] | None = None,
    fittings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": cid,
        "fromComponentId": a[0],
        "fromPortId": a[1],
        "toComponentId": b[0],
        "toPortId": b[1],
        "piping": {
            "pipes": pipes if pipes is not None else [custom_pipe(length, diameter, roughness)],
            "fittings": fittings or [],
        },
    }


def custom_fluid(
    density: float = 998.0, viscosity: float = 1.0e-3, vapor_pressure: float | None = None
) -> dict[str, Any]:
    fluid: dict[str, Any] = {
        "kind": "custom",
        "name": "test liquid",
        "density": density,
        "dynamicViscosity": viscosity,
    }
    if vapor_pressure is not None:
        fluid["vaporPressure"] = vapor_pressure
    return fluid


def project_dict(
    components: list[dict[str, Any]],
    connections: list[dict[str, Any]],
    *,
    fluid: dict[str, Any] | None = None,
    method: str = "colebrook",
    tolerance: float = 1.0e-9,
    max_iterations: int = 100,
    site_elevation: float = 0.0,
    atmospheric_pressure: float | None = None,
    pump_library: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "units": {},
        "siteElevation": site_elevation,
        "solverOptions": {
            "frictionMethod": method,
            "maxIterations": max_iterations,
            "tolerance": tolerance,
        },
    }
    if atmospheric_pressure is not None:
        settings["atmosphericPressure"] = atmospheric_pressure
    return {
        "schemaVersion": 1,
        "id": "test",
        "metadata": {"name": "test", "created": "2026-10-21", "modified": "2026-10-21"},
        "settings": settings,
        "fluid": fluid or custom_fluid(),
        "components": components,
        "connections": connections,
        "pumpLibrary": pump_library or [],
    }


def make_project(
    components: list[dict[str, Any]], connections: list[dict[str, Any]], **kwargs: Any
) -> Project:
    return Project.model_validate(project_dict(components, connections, **kwargs))


def two_reservoirs(
    *, h1: float = 20.0, h2: float = 10.0, **conn: Any
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """R1 (level h1) -- P1 --> R2 (level h2), both at elevation 0."""
    return (
        [reservoir("R1", level=h1), reservoir("R2", level=h2)],
        [connection("P1", ("R1", "port_1"), ("R2", "port_1"), **conn)],
    )


def beside_plugged_gate(project: Project, cv: float = 1.0e-6) -> Project:
    """``project`` beside a part of its own, listed after it: ZR (10 m) -> ZL1 10 m -> ZV (a gate
    at Cv ``cv``) -> ZL2 10 m -> a plug ZP, every size 0.1 m (the plugged families' part of the
    merge of B-bounds, docs/proposals/solver-limits.md §10: no flow, every EGL 10 m). At Cv 1e-6
    every first run of the outer loop meets the gate's singular Newton step, so every solve that
    does not converge without it is due to run again with bridge steps (``status.run_outer_loop``,
    step 4), while the part leaves every answer of ``project`` as it is."""
    components = [
        *project.components,
        _case_reservoir("ZR", 0.0, 10.0, nominal_size=0.1),
        _isolation_valve(
            "ZV", 0.0, "gate", resistance=_flow_coefficient("Cv", cv), nominal_size=0.1
        ),
        _case_plug("ZP", 0.0, nominal_size=0.1),
    ]
    connections = [
        *project.connections,
        _connect("ZL1", "ZR:port_1", "ZV:inlet", [_case_pipe(0.1, 10.0, 4.5e-5)]),
        _connect("ZL2", "ZV:outlet", "ZP:port_1", [_case_pipe(0.1, 10.0, 4.5e-5)]),
    ]
    return project.model_copy(update={"components": components, "connections": connections})


def beside_failing_comb(project: Project, k: int = 10, cv: float = 1.0e-9) -> Project:
    """``project`` beside F4's failing comb, a part of its own listed after it (F4-F1's design,
    W4: docs/proposals/solver-limits.md §10, F4-F1): ZR (10 m) -> ZL0 10 m -> a gate ZV0 (Cv
    ``cv``) -> ``k`` ideal tees ZT0.., each branch 1 m to a gate ZVi (Cv ``cv``) and 1 m on to a
    plug ZPi, the run 10 m between tees and on to an assigned flow ZAF of 0.01 m³/s out, every
    size 0.1 m; Maximum iterations 1000. At k = 10 and Cv 1e-9 every solve meets the gates'
    singular Newton step and ends not converged, and every run again with bridge steps fails
    (bridges within bridges, with either OpenBLAS kernel: the slice's review, F4)."""
    data = project.model_dump(mode="json", by_alias=True, exclude_none=True)
    components, connections = data["components"], data["connections"]

    def gate(cid: str) -> dict[str, Any]:
        return {
            "type": "valve",
            "valveType": "gate",
            "id": cid,
            "name": cid,
            "elevation": 0.0,
            "resistance": {"kind": "Cv", "value": cv},
            "ports": _ports(["inlet", "outlet"]),
        }

    def pipes(length: float = 10.0) -> list[dict[str, Any]]:
        return [custom_pipe(length, 0.1, 4.5e-5)]

    components += [reservoir("ZR", level=10.0), gate("ZV0")]
    connections.append(connection("ZL0", ("ZR", "port_1"), ("ZV0", "inlet"), pipes=pipes()))
    prev: Port = ("ZV0", "outlet")
    for i in range(k):
        components += [tee(f"ZT{i}"), gate(f"ZV{i + 1}"), plug(f"ZP{i}")]
        connections += [
            connection(f"ZM{i}", prev, (f"ZT{i}", "run_inlet"), pipes=pipes()),
            connection(f"ZB{i}", (f"ZT{i}", "branch"), (f"ZV{i + 1}", "inlet"), pipes=pipes(1.0)),
            connection(f"ZE{i}", (f"ZV{i + 1}", "outlet"), (f"ZP{i}", "port_1"), pipes=pipes(1.0)),
        ]
        prev = (f"ZT{i}", "run_outlet")
    components.append(assigned_flow("ZAF", 0.01))
    connections.append(connection("ZME", prev, ("ZAF", "port_1"), pipes=pipes()))
    data["settings"]["solverOptions"]["maxIterations"] = 1000
    return Project.model_validate(data)
