"""A fixed-speed pump with no state under EPANET 2.2's rule runs at its running point, through
the public API (loose ends C, item II; CLAUDE.md D6, D9 as decided for METHOD_VERSION 1.6.5;
TSD §5.4 *Pumps*).

Written from the decisions, the models and the contract by a tester who did not read
``services/``. Every case posts ``POST /api/v1/solve`` through FastAPI's TestClient and checks the
response against the closed forms of ``derivations_running_point`` (the suite's own laws, roots
by ``brentq``), never solver code. D6: heads within 0.5 % or 0.01 m, whichever is looser; flows
within 0.5 % or Qtol (10⁻⁸ m³/s).

**The change** (CLAUDE.md D9, a deliberate departure from EPANET 2.2 decided for 1.6.5): a
fixed-speed pump whose rule has no consistent state (open, the head across it at its running
point exceeds its shutoff head s²H₀(0) but stays within the curve's highest point; closed, the
head across it at zero flow is at or below s²H₀(0)) is reported running at its running point.
The line R1 (2 m) → 10 m → PU → 20 m → R2 on six curve shapes that rise above their 30 m
shutoff head: the drooping curve at R2 31.5, 31.0 and 32.0 m, flat_top, rise_level, rising and
two_maxima at 31.5 m (static rise shutoff − 0.5 m) and 32.0 m (at the shutoff head). Each has
one stable forward root within its highest point (self-checked); droop_then_rise has two stable
forward roots, so it is pinned at the first below (*The first stable root*). Asserted: converged,
PU running at the root's flow and head, both lines' flows, the four port EGLs, and neither
NOT_CONVERGED nor PUMP_FLOW_REVERSAL (the pump runs forward). Other flags are not pinned: the
contract does not fix whether such a point carries one.

**What must not change.** (i) A static rise above the shutoff head and within the curve's
highest point (CS-2's band, R2 32.3 m on every shape): held at no flow, operatingHead the static
rise, PUMP_FLOW_REVERSAL with CS-2's words "but not its curve's peak" and peakHead the highest
point. (ii) A running point above the curve's highest point (the rising curve on a short line,
5 m and 5 m, R2 31.5 m: one root at 0.0764 m³/s, 37.6 m, on the end tangent above 33 m): not
converged, naming PU. (iii) Speed-controlled pumps keep EPANET 2.2's rule: ``test_messages_a2``
(the band at maximum speed, status cycling at minimum speed) is unchanged.

**The first stable root** (CLAUDE.md D9 *Which root*: a pump started from rest reaches the
lowest stable root; docs/proposals/solver-limits.md §4, slice A, METHOD_VERSION 1.6.7). Lines with
two stable forward roots or more (``rp.FIRST_ROOT_CASES``: two_maxima on 2 m + 2 m at R2 32 m,
the hump on 2 m + 2 m at 31.95 m, 30/31/29/36/20 and late_peak_end on 10 m + 20 m at 32 m,
droop_then_rise on 10 m + 20 m at 31.5 and 32 m) run at Q₁, the smallest flow where the PCHIP
head minus the Colebrook system head turns from + to − (``rp.first_stable_root``: brentq on the
curve's falling piece, the residual's sign read on both sides, and g shown positive at every flow
below the piece). Each is posted once per OpenBLAS kernel set, in a process of its own (the
default, and the AVX2 Haswell kernels where the processor has AVX2: on 1.6.5 and 1.6.6 the two
gave different roots on the same line, ccirone2/opensolve-pipe#299, D9 *Zero flow at the shutoff
head*), and asserted as the running cases above are; and Q₁ lies within the first pair of
``POST /api/v1/system-curve`` points (201, from 0) at which the pump's head minus the curve's
turns from + to −, the pair that also holds the closed-form Q₁, the curve's heads there the
line's own H_sys within D6.

Measured on 1.6.4 (``/dev/shm/c-before``, ``git archive d460e06``, these files on PYTHONPATH):
11 of the 36 tests fail, every API case of the change (each 'statuses oscillate between states
already solved (components: PU)', not converged); the 25 that pass there are the self-checks of
the closed forms (19) and the negatives (6: five band cases and the end-tangent case). On the
working tree of 2026-12-02 (the solver change in progress) all 36 pass.

Measured on 3e1a94f (slice D of 1.6.7, whose solved values are 1.6.6's), the cores SciPy's
OpenBLAS reported SkylakeX (default) and Haswell: 12 of the 30 first-root tests fail, the solve
and the system-curve test of each line where 1.6.6 does not run at Q₁: two_maxima 'statuses
oscillate between states already solved (components: PU)' (default) and 0.03168217 m³/s
(Haswell); the hump 0.03306107 (both); 30/31/29/36/20 0.03265823 (Haswell); late_peak_end 0.0
(Haswell). The 18 that pass are the 6 self-checks, droop_then_rise on both kernels (1.6.6 reaches
its first root through D9's hold), and 30/31/29/36/20 and late_peak_end on the default kernels.
On every line the system curve's first + to − pair already holds Q₁; what fails is the solve's
flow.

**The closed tie** (docs/proposals/solver-limits.md §4, trigger T3; ``rp.TIE_CASES``). Lines on
a curve rising at zero flow whose static rise equals the shutoff head s²H₀(0) to the bit (R2 at
the families' level H_R1 + s·s·30 m): six of the slice-A review's random lines (rl_48, rl_49,
rl_298, rl_110, rl_256 and rl_415, at s = 0.8 and 1) and one built here (dip_higher_peak, s =
0.9). Neither of EPANET 2.2's states holds there (D9), so the pump runs at Q₁
(``rp.first_stable_root`` at the line's speed: brentq on the falling piece (s·0.01, s·0.02), the
sign read on both sides, g shown positive at every flow below it). Each line, and its companion
10⁻⁶ m above the shutoff head, is posted once per kernel set in a process of its own, as above.
The tie is asserted as the first-root cases are, solve and system curve. The companion is held
at no flow with CS-2's flag on both kernel sets (D9: a head across at zero flow above the
shutoff head keeps the closed state).

Measured on 3e1a94f (1.6.6's solved values; SkylakeX by default, and Haswell): 28 of the 56 tie
tests fail, the solve and the system-curve test of every tie on both kernel sets. rl_48, rl_49,
rl_298 and dip_higher_peak are at no flow on both. rl_110 is at no flow on the default kernels
and at the later stable root 0.02462950 m³/s on Haswell; rl_256 at no flow and 'statuses
oscillate between states already solved (components: PU)'; rl_415 at the later stable root
0.02655219 m³/s and at no flow. The 28 that pass are the 14 closed-form self-checks and the 14
companions, which 1.6.6 already held at no flow. On every converged tie the system curve's first
+ to − pair already holds Q₁. On HEAD bcdc71d (1.6.7, with T3) all 56 pass on both kernel sets.
"""

import itertools
import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from opensolve_pipe.main import app
from opensolve_pipe.models.project import Project
from tests.reference import derivations as dv
from tests.reference import derivations_messages_a2 as dm
from tests.reference import derivations_running_point as rp
from tests.reference import element_laws as el

SOLVE = "/api/v1/solve"
RELATIVE = 0.005
HEAD_FLOOR = 0.01  # m
FLOW_FLOOR = el.QTOL  # m³/s
PEAK_MARKER = "but not its curve's peak"

_addresses = itertools.count(1)


class Api:
    """POST through the app from a client address of its own (10.97.0.0/16), changed every 40
    requests: the rate limit (60 a minute per client) is never reached, and no bucket is shared
    with the rest of the suite (``tests/unit/test_client_addresses.py``)."""

    def __init__(self) -> None:
        self._client = self._new()
        self._sent = 0

    @staticmethod
    def _new() -> TestClient:
        n = next(_addresses)
        return TestClient(app, client=(f"10.97.{n // 256 % 256}.{n % 256}", 50000))

    def solve(self, project: Project) -> dict[str, Any]:
        if self._sent == 40:
            self._client, self._sent = self._new(), 0
        self._sent += 1
        body = {
            "project": project.model_dump(mode="json", by_alias=True, exclude_none=True),
            "options": {"includeSystemCurve": False},
        }
        response: httpx.Response = self._client.post(SOLVE, json=body)
        assert response.status_code == 200, f"{response.status_code} {response.text[:2000]}"
        state: dict[str, Any] = response.json()["solvedState"]
        return state


@pytest.fixture(scope="module")
def api() -> Api:
    return Api()


def head_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), HEAD_FLOOR)


def flow_ok(got: float | None, want: float) -> bool:
    return got is not None and abs(got - want) <= max(RELATIVE * abs(want), FLOW_FLOOR)


def codes(state: dict[str, Any]) -> list[str]:
    return [f["code"] for f in state["flags"]]


RUNNING_CASES = [
    pytest.param("drooping", rp.SHUTOFF_LESS_HALF, id="drooping-31.5"),
    pytest.param("drooping", 31.0, id="drooping-31.0"),
    pytest.param("drooping", rp.AT_SHUTOFF, id="drooping-32.0"),
    *(
        pytest.param(shape, h2, id=f"{shape}-{h2}")
        for shape in ("flat_top", "rise_level", "rising", "two_maxima")
        for h2 in (rp.SHUTOFF_LESS_HALF, rp.AT_SHUTOFF)
    ),
]


# --------------------------------------------------------------------------- self-checks


@pytest.mark.parametrize("shape", list(rp.SHAPES))
def test_the_pchip_highest_value_is_the_highest_data_point(shape: str) -> None:
    """The suite's PCHIP law sampled densely over the data never exceeds the largest data head
    and reaches it (Fritsch–Carlson monotonicity between data points), and every shape rises
    above its 30 m shutoff head."""
    points = rp.SHAPES[shape]
    top = rp.highest_head(points, 1.0)
    assert rp.highest_by_sampling(points, 1.0) == pytest.approx(top, abs=1.0e-9)
    assert rp.highest_by_sampling(points, 1.0) <= top * (1.0 + 1.0e-12)
    assert dm.shutoff(points, 1.0) == 30.0
    assert top > 30.0


@pytest.mark.parametrize(("shape", "h2"), RUNNING_CASES)
def test_the_running_point_is_the_only_stable_forward_root(shape: str, h2: float) -> None:
    """Item II's conditions hold on the closed form: the static rise at or below the shutoff
    head (closed, the rule re-opens it), exactly one forward root, stable (the pump's slope
    below the system's), its head above the shutoff head (open, the rule closes it) and within
    the curve's highest point."""
    pl = rp.line(shape, h2)
    roots = rp.forward_roots(pl)
    assert len(roots) == 1, roots
    point = rp.rule_ii_point(pl)
    assert point == roots[0]
    assert point.pump_slope < point.system_slope
    shutoff = dm.shutoff(pl.points, 1.0)
    assert dm.static_rise(h2) <= shutoff
    assert point.head - shutoff > el.HTOL
    assert point.head <= rp.highest_head(pl.points, 1.0) * (1.0 + 1.0e-12)
    assert point.head == pytest.approx(rp.system_head(pl, point.flow), abs=1.0e-9)
    assert el.pump_in_curve_range(dm.curve(pl.points), 1.0, point.flow)


@pytest.mark.parametrize("h2", [rp.SHUTOFF_LESS_HALF, rp.AT_SHUTOFF])
def test_droop_then_rise_has_two_stable_forward_roots(h2: float) -> None:
    """Why droop_then_rise is not item II's: besides its root on the falling stretch it has an
    unstable root near its last point and a stable one far out on its rising end tangent
    (about 0.19 m³/s and 176 m), so item II's one-root rule refuses it; its expected answer is
    the first stable root (``test_a_pump_started_from_rest_runs_at_the_first_stable_root``)."""
    roots = rp.forward_roots(rp.line("droop_then_rise", h2))
    assert [r.stable for r in roots] == [True, False, True]
    assert roots[2].flow > 6.0 * 0.03
    assert roots[2].head > rp.highest_head(rp.SHAPES["droop_then_rise"], 1.0)
    with pytest.raises(ValueError, match="2 stable forward roots"):
        rp.rule_ii_point(rp.line("droop_then_rise", h2))


# --------------------------------------------------------------------------- the change


@pytest.mark.parametrize(("shape", "h2"), RUNNING_CASES)
def test_a_pump_with_no_consistent_state_runs_at_its_running_point(
    api: Api, shape: str, h2: float
) -> None:
    """Converged, PU running at the closed-form root Q* with head H(Q*) = H_sys(Q*); both lines
    carry Q*; PU:suction at H_R1 − h_L1(Q*), PU:discharge at h2 + h_L2(Q*)."""
    pl = rp.line(shape, h2)
    point = rp.rule_ii_point(pl)
    state = api.solve(pl.project())
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running"
    assert flow_ok(pu["operatingFlow"], point.flow), (pu["operatingFlow"], point.flow)
    assert head_ok(pu["operatingHead"], point.head), (pu["operatingHead"], point.head)
    for cid in ("L1", "L2"):
        assert flow_ok(state["linkResults"][cid]["flow"], point.flow), cid
    for key, want in rp.port_heads(pl, point.flow).items():
        assert head_ok(state["nodeResults"][key]["egl"], want), (key, want)
    assert "NOT_CONVERGED" not in codes(state)
    assert "PUMP_FLOW_REVERSAL" not in codes(state)


# --------------------------------------------------------------------------- unchanged


@pytest.mark.parametrize("shape", [s for s in rp.SHAPES if s != "drooping"])
def test_a_static_rise_in_the_band_keeps_no_flow(api: Api, shape: str) -> None:
    """(i) CS-2's band on the other shapes (the drooping curve's is ``test_messages_a2``'s): the
    static rise 30.3 m exceeds the 30 m shutoff head and lies within the highest point, so the
    closed state holds by EPANET 2.2's rule (``band_problem``): no flow, every link at zero,
    operatingHead the static rise, and PUMP_FLOW_REVERSAL with CS-2's words and peakHead the
    highest point (its flow is not pinned: on flat_top, rise_level and two_maxima two data points
    share the highest head)."""
    pl = rp.line(shape, rp.IN_BAND)
    assert rp.band_problem(pl) is None
    rise, top = dm.static_rise(rp.IN_BAND), rp.highest_head(pl.points, 1.0)
    state = api.solve(pl.project())
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "no_flow"
    assert pu["operatingFlow"] == 0.0
    assert head_ok(pu["operatingHead"], rise)
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())
    [flag] = [f for f in state["flags"] if f["code"] == "PUMP_FLOW_REVERSAL"]
    assert flag["componentId"] == "PU"
    assert PEAK_MARKER in flag["message"]
    assert head_ok(flag["details"]["peakHead"], top)
    assert head_ok(flag["details"]["headRise"], rise)


def test_a_running_point_above_the_highest_point_is_not_converged(api: Api) -> None:
    """(ii) The rising curve (its end tangent rises) on a short line, 5 m and 5 m, at R2 31.5
    m: closed, the rule re-opens it (static rise 29.5 m); its one forward root, stable, lies on
    the end tangent at 0.0764 m³/s and 37.6 m, above the 33 m highest point, so item II does not
    apply and the solve stays not converged, naming PU."""
    pl = rp.line("rising", rp.SHUTOFF_LESS_HALF, l1=5.0, l2=5.0)
    point = rp.above_top_point(pl)
    assert point.head - rp.highest_head(pl.points, 1.0) > 4.0
    state = api.solve(pl.project())
    assert not state["converged"]
    assert "PU" in state["convergence"]["message"]
    assert "NOT_CONVERGED" in codes(state)


# --------------------------------------------------------------------------- the first stable root

FIRST_ROOT = [pytest.param(case, id=case.name) for case in rp.FIRST_ROOT_CASES]
KERNELS = ("default", "Haswell")
"""OpenBLAS's kernels as SciPy's bundled library picks them (OPENBLAS_CORETYPE unset), and its
AVX2 Haswell kernels forced (the sparse LU of the inner solve runs on them)."""
CURVE_POINTS = 201
"""The system curve's flows, 0 to 1.2 × the curve's last flow (SystemCurveRequest's largest)."""

KERNEL_PROBE = r"""
import ctypes, glob, json, os, sys
import scipy
from fastapi.testclient import TestClient
from opensolve_pipe.main import app


def core():
    where = os.path.join(os.path.dirname(scipy.__file__), os.pardir, "scipy.libs")
    for lib in glob.glob(os.path.join(where, "*openblas*")):
        name = getattr(ctypes.CDLL(lib), "scipy_openblas_get_corename", None)
        if name is not None:
            name.restype = ctypes.c_char_p
            return name().decode()
    return None


client = TestClient(app, client=("10.97.255.254", 50000))
out = {}
for name, project in json.load(sys.stdin).items():
    solve = client.post(
        "/api/v1/solve", json={"project": project, "options": {"includeSystemCurve": False}}
    )
    curve = client.post(
        "/api/v1/system-curve",
        json={"project": project, "pumpId": "PU", "numPoints": int(sys.argv[1])},
    )
    out[name] = {
        "solve": [solve.status_code, solve.json()],
        "curve": [curve.status_code, curve.json()],
    }
print(json.dumps({"core": core(), "cases": out}))
"""
"""Posts every first-root case to /solve and /system-curve in a process of its own, so that
OPENBLAS_CORETYPE chooses its kernels, and reports the core SciPy's OpenBLAS ran (or None). Its
own process has its own app and rate-limit table; it sends 2 requests a case, below the limit."""


def avx2() -> bool:
    """Whether this is Linux on an x86-64 processor with AVX2, where OpenBLAS's Haswell kernels
    can be forced (OpenBLAS runs a forced core without checking that the processor has it)."""
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        return False
    flags = re.search(r"^flags\s*:(.*)$", Path("/proc/cpuinfo").read_text(), re.MULTILINE)
    return flags is not None and "avx2" in flags.group(1).split()


def _probe(kernels: str) -> dict[str, Any]:
    env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_CORETYPE"}
    if kernels != "default":
        env["OPENBLAS_CORETYPE"] = kernels
    projects = {
        case.name: case.line.project().model_dump(mode="json", by_alias=True, exclude_none=True)
        for case in rp.FIRST_ROOT_CASES
    }
    done = subprocess.run(
        [sys.executable, "-c", KERNEL_PROBE, str(CURVE_POINTS)],
        input=json.dumps(projects),
        env=env,
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
        timeout=600,
    )
    result: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


@pytest.fixture(scope="module")
def kernel_runs() -> Callable[[str], dict[str, Any]]:
    """Each kernel set's probe, run once for the module (skipped where it cannot run)."""
    done: dict[str, dict[str, Any]] = {}

    def run(kernels: str) -> dict[str, Any]:
        if kernels == "Haswell" and not avx2():
            pytest.skip("no AVX2 here: OpenBLAS's Haswell kernels cannot be forced")
        if kernels not in done:
            done[kernels] = _probe(kernels)
        if kernels == "Haswell" and done[kernels]["core"] != "Haswell":
            pytest.skip(f"OpenBLAS's Haswell kernels did not run here ({done[kernels]['core']})")
        return done[kernels]

    return run


def _solved(run: dict[str, Any], case: rp.FirstRootCase) -> dict[str, Any]:
    status, body = run["cases"][case.name]["solve"]
    assert status == 200, (status, str(body)[:2000])
    state: dict[str, Any] = body["solvedState"]
    return state


@pytest.mark.parametrize("case", FIRST_ROOT)
def test_the_first_stable_root_is_the_first_crossing_at_every_flow(
    case: rp.FirstRootCase,
) -> None:
    """The closed form: g = H − H_sys has a root on the stated falling piece, + below and −
    above it (brentq; the sign read at Q₁(1 ∓ 10⁻⁹)), and is positive at every flow below the
    piece (``positive_below``: the laminar slope bound near zero, the interval bound beyond), so
    Q₁ is the smallest flow where g turns from + to −. The 6,000-flow scan agrees: its first
    root is Q₁, and at least one more stable root follows. Q₁'s head lies above the 30 m
    shutoff head and within the curve's highest point (the pump runs where EPANET 2.2's rule
    would close it, so D9's hold applies), in turbulent flow. The roots match the figures the
    proposal and D9 quote, to their digits."""
    pl = case.line
    point = rp.first_stable_root(case)
    g = rp.residual(pl)
    lo, hi = case.bracket
    assert g(lo) > 0.0 > g(hi)
    assert lo < point.flow < hi
    assert g(point.flow * (1.0 - rp.SIGN_STEP)) > 0.0 > g(point.flow * (1.0 + rp.SIGN_STEP))
    assert point.stable
    assert point.pump_slope <= 0.0 < point.system_slope  # the falling piece: g falls
    assert rp.system_head_rises(pl, hi)
    certificate = rp.positive_below(pl, lo)
    assert certificate.slope_bound > 100.0 * certificate.laminar_slope
    assert certificate.cells >= 1
    roots = rp.forward_roots(pl)
    assert roots[0].stable
    assert roots[0].flow == pytest.approx(point.flow, rel=1.0e-12)
    assert sum(r.stable for r in roots) >= 2
    assert len(roots) == len(case.quoted)
    for root, quote in zip(roots, case.quoted, strict=True):
        if quote:
            assert f"{root.flow:.{len(quote.split('.')[1])}f}" == quote, (root.flow, quote)
    assert dm.shutoff(pl.points, 1.0) + el.STATE_MARGIN < point.head
    assert point.head <= rp.highest_head(pl.points, 1.0)
    assert point.head == pytest.approx(rp.system_head(pl, point.flow), abs=1.0e-9)
    dv.require_regime(point.flow, dm.D, dm.NU, "turbulent")


@pytest.mark.parametrize("kernels", KERNELS)
@pytest.mark.parametrize("case", FIRST_ROOT)
def test_a_pump_started_from_rest_runs_at_the_first_stable_root(
    case: rp.FirstRootCase, kernels: str, kernel_runs: Callable[[str], dict[str, Any]]
) -> None:
    """Converged, PU running at Q₁ with head H(Q₁) = H_sys(Q₁) (D6), not at a later stable root
    (each at least 0.0129 m³/s, 100 %, further), not at zero flow; both lines carry Q₁; the four
    port EGLs are the closed form's; neither NOT_CONVERGED nor PUMP_FLOW_REVERSAL. With either
    kernel set."""
    pl = case.line
    point = rp.first_stable_root(case)
    state = _solved(kernel_runs(kernels), case)
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running"
    assert flow_ok(pu["operatingFlow"], point.flow), (pu["operatingFlow"], point.flow)
    assert head_ok(pu["operatingHead"], point.head), (pu["operatingHead"], point.head)
    for cid in ("L1", "L2"):
        assert flow_ok(state["linkResults"][cid]["flow"], point.flow), cid
    for key, want in rp.port_heads(pl, point.flow).items():
        assert head_ok(state["nodeResults"][key]["egl"], want), (key, want)
    assert "NOT_CONVERGED" not in codes(state)
    assert "PUMP_FLOW_REVERSAL" not in codes(state)


@pytest.mark.parametrize("kernels", KERNELS)
@pytest.mark.parametrize("case", FIRST_ROOT)
def test_the_running_point_lies_at_the_first_crossing_of_its_system_curve(
    case: rp.FirstRootCase, kernels: str, kernel_runs: Callable[[str], dict[str, Any]]
) -> None:
    """POST /api/v1/system-curve for PU, 201 flows from 0 (SDD §5.1): every point up to the
    crossing has a head, the first pair at which H(Q) − head turns from + to − (H the suite's
    PCHIP law) holds the closed-form Q₁, its heads are the line's H_sys within D6, and the
    solve's flow lies within the pair (D9: the first crossing of the pump curve with the system
    curve the user sees)."""
    pl = case.line
    point = rp.first_stable_root(case)
    run = kernel_runs(kernels)
    status, response = run["cases"][case.name]["curve"]
    assert status == 200, (status, str(response)[:2000])
    points = response["points"]
    assert len(points) == CURVE_POINTS
    assert points[0]["flow"] == 0.0
    law = dm.curve(pl.points)
    crossing = None
    for a, b in pairwise(points):
        assert a["head"] is not None, a
        assert b["head"] is not None, b
        if (
            el.pump_head(law, 1.0, a["flow"]) - a["head"] > 0.0
            and el.pump_head(law, 1.0, b["flow"]) - b["head"] <= 0.0
        ):
            crossing = (a, b)
            break
    assert crossing is not None
    a, b = crossing
    assert a["flow"] < point.flow < b["flow"], (a["flow"], point.flow, b["flow"])
    for p in (a, b):
        assert head_ok(p["head"], rp.system_head(pl, p["flow"])), p
    state = _solved(run, case)
    assert state["converged"], state["convergence"]["message"]
    flow = state["pumpResults"]["PU"]["operatingFlow"]
    assert a["flow"] <= flow <= b["flow"], (a["flow"], flow, b["flow"])


# --------------------------------------------------------------------------- the closed tie

TIES = [pytest.param(case, id=case.name) for case in rp.TIE_CASES]


def _above_name(case: rp.TieCase) -> str:
    return f"{case.name}+1e-6"


def _probe_lines(kernels: str, lines: dict[str, dm.PumpLine]) -> dict[str, Any]:
    """KERNEL_PROBE on these lines, in a process of its own with the kernel set chosen."""
    env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_CORETYPE"}
    if kernels != "default":
        env["OPENBLAS_CORETYPE"] = kernels
    projects = {
        name: pl.project().model_dump(mode="json", by_alias=True, exclude_none=True)
        for name, pl in lines.items()
    }
    done = subprocess.run(
        [sys.executable, "-c", KERNEL_PROBE, str(CURVE_POINTS)],
        input=json.dumps(projects),
        env=env,
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
        timeout=600,
    )
    result: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


@pytest.fixture(scope="module")
def tie_runs() -> Callable[[str], dict[str, Any]]:
    """Each kernel set's probe of the ties and their companions 10⁻⁶ m above (2 requests a
    line, 28 in all, below the rate limit), run once for the module (skipped where it cannot
    run)."""
    done: dict[str, dict[str, Any]] = {}

    def run(kernels: str) -> dict[str, Any]:
        if kernels == "Haswell" and not avx2():
            pytest.skip("no AVX2 here: OpenBLAS's Haswell kernels cannot be forced")
        if kernels not in done:
            lines: dict[str, dm.PumpLine] = {}
            for case in rp.TIE_CASES:
                lines[case.name] = case.line
                lines[_above_name(case)] = case.above
            done[kernels] = _probe_lines(kernels, lines)
        if kernels == "Haswell" and done[kernels]["core"] != "Haswell":
            pytest.skip(f"OpenBLAS's Haswell kernels did not run here ({done[kernels]['core']})")
        return done[kernels]

    return run


def _state(run: dict[str, Any], name: str) -> dict[str, Any]:
    status, body = run["cases"][name]["solve"]
    assert status == 200, (status, str(body)[:2000])
    state: dict[str, Any] = body["solvedState"]
    return state


@pytest.mark.parametrize("case", TIES)
def test_a_closed_tie_is_a_tie_and_its_first_crossing_a_stable_root(case: rp.TieCase) -> None:
    """The closed form (``rp`` *The closed tie*): R2 at the families' level puts the static rise
    at s²H₀(0) to the bit, so g(0) = 0, on a curve rising at zero flow; g = H − H_sys has a root
    on the falling piece (s·0.01, s·0.02), + below and − above it (brentq; the sign read at
    Q₁(1 ∓ 10⁻⁹)), and is positive at every flow below the piece (``positive_below``), so Q₁ is
    the smallest flow where g turns from + to −, and stable (g falls through it). The 6,000-flow
    scan agrees, its roots are the digits written into the derivation, and every later root
    lies outside D6's tolerance of Q₁, so the solve's flow tells them apart. D9's hold applies:
    closed, the head across at zero flow is at most s²H₀(0) (equal), so the rule re-opens it;
    open at Q₁, the head lies above s²H₀(0) + STATE_MARGIN, so the rule closes it; Q₁'s head
    lies within the curve's highest point, in turbulent flow."""
    pl = case.line
    s = case.speed
    shutoff = dm.shutoff(pl.points, s)
    assert pl.points[0][1] == rp.TIE_SHUTOFF
    assert dm.static_rise(pl.h2) == shutoff  # to the bit
    g = rp.residual(pl)
    assert g(0.0) == 0.0
    assert el.head_fit(dm.curve(pl.points)).slope(0.0) > 0.0
    point = rp.first_stable_root(case)
    lo, hi = case.bracket
    assert g(lo) > 0.0 > g(hi)
    assert lo < point.flow < hi
    assert g(point.flow * (1.0 - rp.SIGN_STEP)) > 0.0 > g(point.flow * (1.0 + rp.SIGN_STEP))
    assert point.stable
    assert point.pump_slope <= 0.0 < point.system_slope  # the falling piece: g falls
    assert rp.system_head_rises(pl, hi)
    certificate = rp.positive_below(pl, lo)
    assert certificate.slope_bound > 100.0 * certificate.laminar_slope
    assert certificate.cells >= 1
    roots = rp.forward_roots(pl)
    assert roots[0].stable
    assert roots[0].flow == pytest.approx(point.flow, rel=1.0e-12)
    assert len(roots) == len(case.quoted)
    for root, quote in zip(roots, case.quoted, strict=True):
        assert f"{root.flow:.{len(quote.split('.')[1])}f}" == quote, (root.flow, quote)
    assert not any(flow_ok(root.flow, point.flow) for root in roots[1:])
    assert point.head - shutoff > el.STATE_MARGIN
    assert point.head <= rp.highest_head(pl.points, s)
    assert point.head == pytest.approx(rp.system_head(pl, point.flow), abs=1.0e-9)
    dv.require_regime(point.flow, dm.D, dm.NU, "turbulent")


@pytest.mark.parametrize("case", TIES)
def test_above_a_tie_the_closed_state_holds(case: rp.TieCase) -> None:
    """The companion 10⁻⁶ m above (``rp`` *Above the tie*): its static rise exceeds s²H₀(0) by
    10⁻⁶ m (to 10⁻¹² m), so EPANET 2.2's rule keeps the pump closed (it re-opens only at or
    below s²H₀(0), D9); every forward root the scan finds has a head above s²H₀(0) +
    STATE_MARGIN, where the rule closes an open pump; any balance near zero flow lies within Qtol
    of it; and the static rise lies within the curve's highest point by more than STATE_MARGIN
    (CS-2's band)."""
    pl = case.above
    s = case.speed
    shutoff = dm.shutoff(pl.points, s)
    rise = dm.static_rise(pl.h2)
    assert rise - shutoff == pytest.approx(rp.ABOVE, abs=1.0e-12)
    assert rp.highest_head(pl.points, s) - rise > el.STATE_MARGIN
    roots = rp.forward_roots(pl)
    assert len(roots) == len(case.quoted)
    assert all(root.head - shutoff > el.STATE_MARGIN for root in roots)
    assert rp.near_zero_balance_bound(case) < el.QTOL


@pytest.mark.parametrize("kernels", KERNELS)
@pytest.mark.parametrize("case", TIES)
def test_a_closed_tie_runs_at_its_first_crossing(
    case: rp.TieCase, kernels: str, tie_runs: Callable[[str], dict[str, Any]]
) -> None:
    """Converged, PU running at Q₁ with head H(Q₁) = H_sys(Q₁) (D6), not at zero flow and not
    at a later root; both lines carry Q₁; the four port EGLs are the closed form's; neither
    NOT_CONVERGED nor PUMP_FLOW_REVERSAL. With either kernel set."""
    pl = case.line
    point = rp.first_stable_root(case)
    state = _state(tie_runs(kernels), case.name)
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "running", pu
    assert flow_ok(pu["operatingFlow"], point.flow), (pu["operatingFlow"], point.flow)
    assert head_ok(pu["operatingHead"], point.head), (pu["operatingHead"], point.head)
    for cid in ("L1", "L2"):
        assert flow_ok(state["linkResults"][cid]["flow"], point.flow), cid
    for key, want in rp.port_heads(pl, point.flow).items():
        assert head_ok(state["nodeResults"][key]["egl"], want), (key, want)
    assert "NOT_CONVERGED" not in codes(state)
    assert "PUMP_FLOW_REVERSAL" not in codes(state)


@pytest.mark.parametrize("kernels", KERNELS)
@pytest.mark.parametrize("case", TIES)
def test_a_closed_tie_lies_at_the_first_crossing_of_its_system_curve(
    case: rp.TieCase, kernels: str, tie_runs: Callable[[str], dict[str, Any]]
) -> None:
    """POST /api/v1/system-curve for PU, 201 flows from 0: every point up to the crossing has a
    head, the first pair at which s²H₀(Q/s) − head turns from + to − holds the closed-form Q₁,
    its heads are the line's H_sys within D6, and the solve's flow lies within the pair."""
    pl = case.line
    point = rp.first_stable_root(case)
    run = tie_runs(kernels)
    status, response = run["cases"][case.name]["curve"]
    assert status == 200, (status, str(response)[:2000])
    points = response["points"]
    assert len(points) == CURVE_POINTS
    assert points[0]["flow"] == 0.0
    law = dm.curve(pl.points)
    crossing = None
    for a, b in pairwise(points):
        assert a["head"] is not None, a
        assert b["head"] is not None, b
        if (
            el.pump_head(law, case.speed, a["flow"]) - a["head"] > 0.0
            and el.pump_head(law, case.speed, b["flow"]) - b["head"] <= 0.0
        ):
            crossing = (a, b)
            break
    assert crossing is not None
    a, b = crossing
    assert a["flow"] < point.flow < b["flow"], (a["flow"], point.flow, b["flow"])
    for p in (a, b):
        assert head_ok(p["head"], rp.system_head(pl, p["flow"])), p
    state = _state(run, case.name)
    assert state["converged"], state["convergence"]["message"]
    flow = state["pumpResults"]["PU"]["operatingFlow"]
    assert a["flow"] <= flow <= b["flow"], (a["flow"], flow, b["flow"])


@pytest.mark.parametrize("kernels", KERNELS)
@pytest.mark.parametrize("case", TIES)
def test_a_micrometre_above_a_tie_stays_closed_at_no_flow(
    case: rp.TieCase, kernels: str, tie_runs: Callable[[str], dict[str, Any]]
) -> None:
    """CS-2 (D9: a pump whose head across it at zero flow is above its shutoff head is still
    held at no flow): converged, PU at no flow with operatingFlow 0 and every link at 0,
    operatingHead the static rise, each pump port at its reservoir's head, and one
    PUMP_FLOW_REVERSAL on PU, invalid, with CS-2's words "but not its curve's peak", headRise the
    static rise, shutoffHead s²H₀(0), and peakHead and peakFlow s² × and s × the highest data
    point's head and flow. With either kernel set."""
    pl = case.above
    s = case.speed
    rise = dm.static_rise(pl.h2)
    peak_flow, peak_head = dm.curve_peak(pl.points, s)
    state = _state(tie_runs(kernels), _above_name(case))
    assert state["converged"], state["convergence"]["message"]
    pu = state["pumpResults"]["PU"]
    assert pu["status"] == "no_flow", pu
    assert pu["operatingFlow"] == 0.0
    assert head_ok(pu["operatingHead"], rise), (pu["operatingHead"], rise)
    assert all(link["flow"] == 0.0 for link in state["linkResults"].values())
    assert head_ok(state["nodeResults"]["PU:suction"]["egl"], dm.H_R1)
    assert head_ok(state["nodeResults"]["PU:discharge"]["egl"], pl.h2)
    [flag] = [f for f in state["flags"] if f["code"] == "PUMP_FLOW_REVERSAL"]
    assert flag["componentId"] == "PU"
    assert flag["severity"] == "invalid"
    assert PEAK_MARKER in flag["message"], flag["message"]
    details = flag["details"]
    assert head_ok(details["headRise"], rise)
    assert head_ok(details["shutoffHead"], dm.shutoff(pl.points, s))
    assert head_ok(details["peakHead"], peak_head)
    assert flow_ok(details["peakFlow"], peak_flow)
