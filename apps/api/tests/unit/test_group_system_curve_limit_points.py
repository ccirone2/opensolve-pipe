"""The group system curve's limit points (docs/proposals/loose-ends.md §2 SC-4; open-defects-2.md
§3 C3; CLAUDE.md D21, D10).

As /system-curve has since 1.6.2, the group system curve (POST /api/v1/pump-group-curve, curve
'system') solves one more point where its range beyond the station's flow limit, or below its
floor, begins (``limit_flows`` with the station's forced link from S to D), where that flow lies
inside the range and the window between them and is neither one of the evenly spaced flows nor
the duty's, each alone after them from the network's initial state, and returns them in
``limitPoints``, in /system-curve's point form (SystemCurvePoint, its npshAvailable null: no
NPSHa along a group curve). There an FCV downstream of the station sits at its switch, so the
chart turns vertical at its setpoint wherever the duty is; on 1.6.2 the curve stopped at the last
grid flow below it.

The network: ``tests/fixtures/pump_groups_input.fcv_outside_project`` (``fcv-outside``: PA and
PB in parallel between ideal tees, FCV FC on the delivery pipe, split into L2 and L2x around it),
its FCV at its 0.06 m³/s or at 0.04 m³/s, with PB off for a duty/standby case. With FC fully open
(an ideal valve loses nothing, D9) the rise the rest of the network needs at a station flow Q is
the closed form H_R2 − H_R1 + h_L1(Q) + h_L2(Q) + h_L2x(Q) of the reference derivations
(``tests/reference/derivations_pump_groups.group_system_rise``, the line losses by Darcy–Weisbach
with f from fluids' Colebrook, ``Line.head_loss``). The setpoints and ranges are test inputs.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.project import Project
from opensolve_pipe.services.fluids import fluid_properties
from opensolve_pipe.services.pump_groups import (
    find_station,
    group_curve,
    group_system_curve,
    system_network,
)
from opensolve_pipe.services.solver import system_curve
from opensolve_pipe.services.solver.builder import build_network
from opensolve_pipe.services.solver.system_curve import system_curve_points
from tests.fixtures import pump_groups_input as pgi
from tests.reference import derivations_pump_groups as dg

from .test_system_curve_limit_points import _floor

PUMPS = ["PA", "PB"]


def _fcv(setpoint: float | None = None, pb_off: bool = False) -> dict[str, Any]:
    data = pgi.fcv_outside_project()
    if setpoint is not None:
        next(c for c in data["components"] if c["id"] == "FC")["setpoint"] = setpoint
    if pb_off:
        next(c for c in data["components"] if c["id"] == "PB")["status"] = "off"
    return data


def _open_rise(data: dict[str, Any], q: float) -> float:
    """H_sys,open(Q) with FC fully open: the reference derivations' closed form."""
    project = Project.model_validate(data)
    lines = tuple(dg.line_of(project, cid) for cid in ("L1", "L2", "L2x"))
    return dg.group_system_rise(
        dg.reservoir_head(project, "R1"), dg.reservoir_head(project, "R2"), lines, q
    )


def _alone(data: dict[str, Any], q: float) -> Any:
    """The group system curve's point at q solved alone from the network's initial state, on a
    fresh system network (``system_network``)."""
    project = Project.model_validate(data)
    built = build_network(project, fluid_properties(project.fluid))
    station = find_station(project, built, tuple(PUMPS), pressure_controls=False)
    view, forced = system_network(built, station)
    options = project.settings.solver_options
    [p] = system_curve_points(
        view, forced, [q], tolerance=options.tolerance, max_iterations=options.max_iterations
    )
    return p


def _assert_switch(p: Any, open_rise: float) -> None:
    assert (p.head, p.converged) == (None, False)
    assert p.reason is not None, p.message
    assert (p.reason.code, p.reason.component_ids, p.reason.open_head_bound) == (
        "valve_at_switch",
        ("FC",),
        "lower",
    )
    assert p.reason.open_head == pytest.approx(open_rise, rel=1e-5)
    assert p.npsh_available is None


def test_a_limit_point_at_the_fcv_s_setpoint_off_the_grid() -> None:
    """``fcv-outside`` as shipped: the duty is 45.6 L/s, below FC's 60 L/s, and the default range
    (0 to 125.8 L/s, 41 flows about 3.1 L/s apart) has no flow at 60 L/s. The limit point there is
    FC's switch, any rise at or above the open one holding; the grid and the duty's point are as
    before, the grid's flows above the setpoint without a steady state."""
    data = _fcv()
    sc = group_system_curve(Project.model_validate(data), PUMPS)
    assert sc.duty is not None
    assert sc.flow_range is not None
    assert sc.duty.flow < 0.06
    assert len(sc.system_points) == 42  # 41 flows and the duty's
    assert 0.06 not in [p.flow for p in sc.system_points]
    [at] = sc.limit_points
    assert at.flow == 0.06
    _assert_switch(at, _open_rise(data, 0.06))
    assert at.message.startswith("the rise across the station is undetermined: at this flow FCV")
    assert at == _alone(data, 0.06)
    beyond = [p for p in sc.system_points if p.flow > 0.06]
    assert beyond
    assert all(p.reason == "beyond_limit" and p.limit_flow == 0.06 for p in beyond)
    check = sc.system_duty_check
    assert check is not None
    assert check.agrees
    assert check.head is not None


def test_on_the_grid_the_grid_point_stands_for_the_limit() -> None:
    """0 to 80 L/s in 41 flows, 2 L/s apart: 60 L/s is a grid flow, already FC's switch (as on
    1.6.2), so no limit point is added."""
    data = _fcv()
    sc = group_system_curve(Project.model_validate(data), PUMPS, flow_min=0.0, flow_max=0.08)
    assert sc.limit_points == []
    [on] = [p for p in sc.system_points if p.flow == pytest.approx(0.06, rel=1e-12)]
    assert (on.head, on.reason, on.component_ids, on.open_head_bound) == (
        None,
        "valve_at_switch",
        ["FC"],
        "lower",
    )
    assert on.open_head == pytest.approx(_open_rise(data, on.flow), rel=1e-5)


def test_a_duty_standby_station_s_other_lineup_meets_the_vertical() -> None:
    """FC at 40 L/s, PB off in the case shown: the duty is 37.7 L/s with FC open, and the default
    range has no flow at 40 L/s, so the limit point is FC's switch there. With both pumps on the
    FCV throttles: that lineup's duty is at 40 L/s with a rise above the open one, on the
    vertical that the shown case's curve now has (the group chart's other lineups ask the same
    curve, CLAUDE.md D24); on 1.6.2 its ring fell in the gap after 38.6 L/s."""
    data = _fcv(0.04, pb_off=True)
    sc = group_system_curve(Project.model_validate(data), PUMPS)
    assert sc.duty is not None
    assert sc.duty.flow < 0.04
    assert 0.04 not in [p.flow for p in sc.system_points]
    [at] = sc.limit_points
    assert at.flow == 0.04
    open_rise = _open_rise(data, 0.04)
    _assert_switch(at, open_rise)
    both = group_curve(Project.model_validate(_fcv(0.04)), PUMPS)
    assert both.duty is not None
    assert both.duty.flow == pytest.approx(0.04, rel=1e-9)
    assert both.duty.head > open_rise + 1.0


def test_no_limit_point_where_the_duty_is_at_the_limit() -> None:
    """Both pumps on with FC at 40 L/s: the duty's flow is FC's setpoint, and the duty's point,
    solved first from the case's solve, is FC's switch (open-defects-2.md §3 C2): it stands for
    the limit, which gets no second point."""
    data = _fcv(0.04)
    sc = group_system_curve(Project.model_validate(data), PUMPS)
    assert sc.duty is not None
    assert sc.duty.flow == pytest.approx(0.04, rel=1e-9)
    assert sc.limit_points == []
    [at] = [p for p in sc.system_points if p.is_duty]
    assert (at.head, at.reason) == (None, "valve_at_switch")


def test_a_station_of_one_pump_has_the_pump_s_own_limit_points() -> None:
    """The same code with the station's virtual link in place of the pump's own link: a station
    of ``_floor``'s one pump has /system-curve's floor point, 0.015 m³/s (D1's flow less V1's
    setpoint), with the same rise and reason. The limit, D1's 0.02 m³/s, is the duty's flow (the
    solve runs the pump at D1's flow), so it has no limit point of its own."""
    net = _floor()
    one = group_system_curve(net, ["PU"], flow_min=0.0, flow_max=0.048, num_points=41)
    own = system_curve(net, "PU")
    assert one.duty is not None
    assert one.duty.flow == pytest.approx(0.02, rel=1e-9)
    [floor, _] = own.limit_points
    [at] = one.limit_points
    assert at.flow == floor.flow
    assert at.reason is not None
    assert floor.reason is not None
    assert (at.head, at.reason.code, at.reason.component_ids, at.reason.open_head_bound) == (
        floor.head,
        floor.reason.code,
        floor.reason.component_ids,
        floor.reason.open_head_bound,
    )
    assert at.reason.open_head == floor.reason.open_head


def _post(body: dict[str, Any]) -> dict[str, Any]:
    client = TestClient(app, client=("198.51.120.1", 50000))
    response = client.post("/api/v1/pump-group-curve", json=body)
    assert response.status_code == 200, response.text
    out: dict[str, Any] = response.json()
    return out


def test_the_api_sends_the_limit_points_in_system_curve_s_form() -> None:
    """POST /api/v1/pump-group-curve, curve 'system': ``limitPoints`` beside ``systemPoints``, each
    in /system-curve's point form (its keys, npshAvailable null), FC's switch at 60 L/s; curve
    'group' sends an empty list."""
    data = _fcv()
    body = _post({"project": data, "pumpIds": PUMPS, "curve": "system"})
    [at] = body["limitPoints"]
    curve = TestClient(app, client=("198.51.120.2", 50000)).post(
        "/api/v1/system-curve", json={"project": data, "pumpId": "PA"}
    )
    assert curve.status_code == 200, curve.text
    assert set(at) == set(curve.json()["points"][0])
    assert {k: at[k] for k in ("flow", "head", "converged", "reason", "componentIds")} == {
        "flow": 0.06,
        "head": None,
        "converged": False,
        "reason": "valve_at_switch",
        "componentIds": ["FC"],
    }
    assert (at["openHeadBound"], at["npshAvailable"]) == ("lower", None)
    assert at["openHead"] == pytest.approx(_open_rise(data, 0.06), rel=1e-5)
    assert 0.06 not in [p["flow"] for p in body["systemPoints"]]
    group = _post({"project": data, "pumpIds": PUMPS, "curve": "group"})
    assert group["limitPoints"] == []
