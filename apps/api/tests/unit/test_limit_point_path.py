"""Which head of many the solver lands on: a pin of its path, not of its correctness.

At the bound Q0 = 0.021 m³/s of ``derivations_limit_bounds.BoundedBelow`` every head across the pump
from H_low = 15.299 m up is a steady state, and the system curve's point there keeps the one its
solve finds (CLAUDE.md D10). The reference suite asserts what the closed form gives: that the head
is on that ray and holds (``tests/reference/test_limit_bounds.py``). These tests pin which one it
is today, H_kept = 21.763 m, the state with CVa, V1 and the PRV open, which the solve reaches from
the network's initial state (measured in method 1.6.7, on both OpenBLAS kernels and in both
component orders). A change that lands on another head of the ray is no less correct (CLAUDE.md
D13): it names itself in ``METHOD_CHANGELOG`` and moves this pin.
"""

import pytest

from opensolve_pipe.services.solver import system_curve
from tests.reference import derivations_limit_bounds as lb
from tests.reference import derivations_limit_verticals as dl
from tests.reference.test_limit_bounds import head_ok

ORDERS: list[dl.Order] = ["as listed", "reversed"]


@pytest.mark.parametrize("order", ORDERS)
def test_the_limit_point_lands_on_the_head_with_every_valve_open(order: dl.Order) -> None:
    net = lb.BoundedBelow()
    curve = system_curve(net.project(order=order), "PU")
    [at] = curve.limit_points
    assert at.flow == pytest.approx(net.q0, rel=1e-12)
    assert head_ok(at.head, net.kept_head()), (at.head, net.kept_head())


@pytest.mark.parametrize("order", ORDERS)
def test_the_grid_point_on_the_limit_lands_there_too(order: dl.Order) -> None:
    net = lb.BoundedBelow()
    q0 = net.q0
    project = net.project(order=order)
    curve = system_curve(project, "PU", flow_min=0.0, flow_max=2.0 * q0, num_points=5)
    assert curve.points[2].flow == q0
    assert head_ok(curve.points[2].head, net.kept_head()), (curve.points[2].head, net.kept_head())
