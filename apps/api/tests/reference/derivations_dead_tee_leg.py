"""Closed form for an element beyond a Crane tee leg that its own status rule opens (CLAUDE.md
D9: EPANET 2.2's status rules on the EGL, every element obeying its own rule at the answer;
TSD §5.4 *Closed-off sections* and *Branches*; METHOD_VERSION 1.6.5).

Written from TSD §5.4, the models and the suite's own laws by a tester who did not read
``services/``; nothing here imports ``opensolve_pipe.services``. The laws: ``line.Line``
(Darcy–Weisbach, f from ``fluids.friction.Colebrook`` (Colebrook 1939)); ``element_laws.pump_head``
(SciPy's ``PchipInterpolator`` through the rated-speed points, design §2.2); the Crane TP-410 tee
functions of ``fluids.fittings`` on the combined-flow velocity (``element_laws.branch_losses``,
design §5.4); an ideal control valve, K = 0 fully open (``element_laws.default_valve_k``, D9);
the PRV and FCV rules of EPANET 2.2 prvstatus / fcvstatus in EGL form
(``element_laws.valve_state_problem``, h_set = z + p_set/(ρg) + v²/(2g) on the outlet pipe,
``element_laws.setpoint_head``); EPANET 2.2 pumpstatus (``element_laws.pump_state_problem``).
Every elevation, level, length, bore, roughness (4.5·10⁻⁵ m, a custom pipe), curve point and
setting is a test input; the liquid is the suite's test liquid A (998 kg/m³, 1 mPa·s).

The defect (loose ends C, item I)
---------------------------------

Beyond a Crane tee leg that carries zero flow, a PRV, a pump, an FCV or a check valve could be
left closed although its own rule, at every head the network can have at its ports, opens it.
Network A of the defect report (R0 20 m, PRV set at 290,685.36 Pa(g), R7 25 m) was reported with
'PR5' closed off ('ISOLATED_SECTION ... closed off: PR5, T3') and the pump at the FCV's 0.01
m³/s; its right answer has the pump beyond its curve's last point (about 0.052 m³/s by the law
below). ``prv_open_beyond_crane_tee`` is A's shape with R7 at 50 m and the PRV set at 550 kPa(g)
(56.2 m of the liquid), which puts the pump inside its curve's data (0.0328 m³/s).

The network (all at elevation 0, every pipe 0.1 m bore)::

    R0 (level 20 m) → L2 (5 m) → PU1 (curve 45/44/41/35.5/27 m at 0…0.04 m³/s, s = 1)
      → L4 (5 m) → T3 (Crane tee) run_inlet
    T3 branch → L6 (5 m) → PR5 (PRV, ideal, 550 kPa(g)) → L8 (5 m) → R7 (level 50 m)
    T3 run_outlet → L10 (10 m) → FC9 (FCV, ideal, 0.01 m³/s) → L12 (5 m) → R11 (level 15 m)

**The answer.** PR5 open (its outlet's EGL below h_set: open, an ideal PRV passes its flow with
no loss), FC9 active (it passes its setpoint q_F = 0.01 m³/s), PU1 running. With Q the pump's
flow, the branch carries q_b = Q − q_F and T3 diverges from run_inlet. Along the line

    E_s = H_R0 − h_L2(Q),   E_d = E_s + H(Q),   E_T = E_d − h_L4(Q)      (T3:run_inlet)
    E_b = E_T − K_b(q_b/Q) v_T²/(2g),   E_r = E_T − K_r(q_b/Q) v_T²/(2g)  (branch, run_outlet)

with K_b, K_r from ``fluids.fittings.K_branch_diverging_Crane`` / ``K_run_diverging_Crane`` at
the split, v_T = Q/A on L4, and the open PRV's branch closes on R7:

    E_b(Q) − h_L6(q_b) − h_L8(q_b) = H_R7                                  (one equation in Q)

solved by ``brentq`` (the left side falls as Q rises: the pump head falls, every loss rises;
checked by sampling, so the root is unique). FC9's ports: E_r − h_L10(q_F) and H_R11 +
h_L12(q_F).

**Every element obeys its own rule there** (guards, each inequality cleared by STATE_MARGIN):
PU1 running (head below its 45 m shutoff, inside its curve's data); PR5 open (h_set − E_out ≥
margin; prvstatus); FC9 active (head across it above its fully open loss, 0); the split clear of
the Crane steps 0.4, 0.5, 0.6; every line turbulent. And the alternatives fail:

- **PR5 closed.** Then L6 and L8 carry nothing, PU1 passes q_F alone, and T3's branch port can
  hold any head between its two zero-flow readings (``element_laws.zero_flow_limits``: flow just
  leaving and just entering the dead leg). At each of them, and so at every head between, PR5's
  inlet clears h_set while its outlet (R7's 50 m) lies below it: prvstatus takes a closed PRV
  with H_in > h_set and H_out < h_set active (``valve_state_problem`` says closed is wrong). The
  closed state is the defect's answer, and the rule rejects it at every head the network can have
  there.
- **PR5 active.** Its outlet would sit at h_set(q_b) = p_set/(ρg) + v²/(2g) = H_R7 + h_L8(q_b),
  that is h_L8(q_b) − v²/(2g) = p_set/(ρg) − H_R7 = 6.2 m; L8 (5 m) loses less than one velocity
  head wherever it is turbulent (f L/D about 0.8), so no flow satisfies it (sampled from 10⁻⁷ to
  1 m³/s): no active state.

The case file carries the info flag CONTROL_VALVE_SETPOINT_NOT_MET on PR5 (an open PRV is below
its setting).

``NETWORK_A`` is network A exactly as reported, solved by the same laws (the pump beyond its
curve's data); ``test_dead_tee_leg.py`` runs both through the API and checks every element's
rule at the solver's own reported state.

On 1.6.4 (``/dev/shm/c-before``, ``git archive d460e06``): the case reports PR5 closed off
('ISOLATED_SECTION', PR5 and T3 with no result), L6 and L8 at zero and the pump at 0.01 m³/s, so
``test_reference_cases.py::test_reference_case[prv_open_beyond_crane_tee]`` fails there; the
self-checks of the case (``test_derivation_checks.py``, ``test_derivations_current.py``) read no
solver and pass on either. On the working tree of 2026-12-02 (the solver change in progress) the
case passes.
"""

import itertools
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from opensolve_pipe.models.components import ControlValve
from opensolve_pipe.models.project import Project
from opensolve_pipe.models.pumps import PumpCurve
from tests.reference import derivations as dv
from tests.reference import element_laws as el
from tests.reference.case_format import (
    Expected,
    ReferenceCase,
    control_valve,
    crane_tee,
    custom_fluid,
    make_project,
    pump,
    pump_curve,
    reservoir,
)
from tests.reference.line import Line, require_turbulent

FLUID_NAME, RHO, MU = dv.FLUID_A
NU = MU / RHO
"""m²/s: the test liquid A (998 kg/m³, 1 mPa·s; a test input)."""
D = 0.1
"""m: the bore of every pipe (a test input)."""
TEE_ANGLE = 90.0
"""Degrees: a tee's branch angle in the Crane functions (as ``derivations_branches``)."""
STEP_MARGIN = 0.05
"""Smallest allowed distance of the solved split from a Crane correlation step (as
``derivations_branches``)."""


def _source(name: str, method: str) -> str:
    return dv.source(name, method, "derivations_dead_tee_leg")


def curve() -> PumpCurve:
    """The defect report's curve (test input): curve_a's points, without an NPSHr curve."""
    return pump_curve("C1", [(0.0, 45.0), (0.01, 44.0), (0.02, 41.0), (0.03, 35.5), (0.04, 27.0)])


@dataclass(frozen=True)
class TeeLine:
    """Network A's shape (module docstring): levels, PRV setting and FCV setpoint are inputs."""

    r0: float = 20.0
    r7: float = 50.0
    r11: float = 15.0
    prv_setting: float = 550000.0
    fcv_setpoint: float = 0.01

    l2 = Line(D, 5.0)
    l4 = Line(D, 5.0)
    l6 = Line(D, 5.0)
    l8 = Line(D, 5.0)
    l10 = Line(D, 10.0)
    l12 = Line(D, 5.0)

    def prv(self) -> ControlValve:
        return control_valve("PR5", 0.0, "prv", self.prv_setting)

    def fcv(self) -> ControlValve:
        return control_valve("FC9", 0.0, "fcv", self.fcv_setpoint)

    def tee_flows(self, q: float, q_branch: float) -> dict[str, float]:
        """Flows into T3 at each port: Q in at run_inlet, q_b out of the branch, the rest out of
        run_outlet."""
        return {"run_inlet": q, "branch": -q_branch, "run_outlet": -(q - q_branch)}

    def tee(self, q: float, q_branch: float) -> el.BranchLosses:
        flows = self.tee_flows(q, q_branch)
        return el.branch_losses("tee", TEE_ANGLE, flows, dict.fromkeys(flows, D), NU)

    def run_inlet_egl(self, q: float) -> float:
        """E_T = H_R0 − h_L2(Q) + H(Q) − h_L4(Q)."""
        return self.r0 - self.l2.head_loss(q, NU) + self.pump_head(q) - self.l4.head_loss(q, NU)

    def pump_head(self, q: float) -> float:
        return el.pump_head(curve(), 1.0, q)

    def heads(self, q: float) -> dict[str, float]:
        """Every port's EGL with PR5 open and FC9 active at pump flow Q."""
        q_f = self.fcv_setpoint
        q_b = q - q_f
        e_s = self.r0 - self.l2.head_loss(q, NU)
        e_d = e_s + self.pump_head(q)
        e_t = e_d - self.l4.head_loss(q, NU)
        offsets = self.tee(q, q_b).offsets
        e_b = e_t + offsets["branch"]
        e_r = e_t + offsets["run_outlet"]
        e_prv = e_b - self.l6.head_loss(q_b, NU)
        return {
            "R0:port_1": self.r0,
            "PU1:suction": e_s,
            "PU1:discharge": e_d,
            "T3:run_inlet": e_t,
            "T3:branch": e_b,
            "T3:run_outlet": e_r,
            "PR5:inlet": e_prv,
            "PR5:outlet": e_prv,
            "R7:port_1": self.r7,
            "FC9:inlet": e_r - self.l10.head_loss(q_f, NU),
            "FC9:outlet": self.r11 + self.l12.head_loss(q_f, NU),
            "R11:port_1": self.r11,
        }

    def branch_residual(self, q: float) -> float:
        """E_b(Q) − h_L6(q_b) − h_L8(q_b) − H_R7: zero at the answer."""
        q_b = q - self.fcv_setpoint
        return self.heads(q)["PR5:inlet"] - self.l8.head_loss(q_b, NU) - self.r7

    def pump_flow(self) -> float:
        """The root Q of ``branch_residual`` on (q_F, 0.1] (brentq), unique: the residual falls
        strictly over a grid of the bracket (sampled)."""
        low, high = self.fcv_setpoint * (1.0 + 1.0e-9), 0.1
        grid = np.linspace(low, high, 2001)
        values = [self.branch_residual(float(q)) for q in grid]
        if not all(b < a for a, b in itertools.pairwise(values)):
            raise ValueError("the branch residual does not fall over the bracket")
        return float(brentq(self.branch_residual, low, high, xtol=1.0e-16, rtol=1.0e-15))

    def held_head(self, q_branch: float) -> float:
        """h_set(q_b) at PR5's outlet (z 0, the outlet pipe L8)."""
        return el.setpoint_head(0.0, self.prv_setting, RHO, q_branch, D)

    def rule_problems(
        self,
        q: float,
        heads: dict[str, float],
        margin: float = el.STATE_MARGIN,
        q_fcv: float | None = None,
        q_rel_tol: float = 1.0e-12,
    ) -> list[str]:
        """What breaks an element's own rule at pump flow Q, branch flow Q − q_F (or the FCV's
        flow ``q_fcv``) and these port EGLs: PU1 running (pumpstatus), PR5 open (prvstatus), FC9
        active (fcvstatus), each inequality cleared by ``margin`` (−HTOL: the rules exactly)."""
        q_f = self.fcv_setpoint if q_fcv is None else q_fcv
        q_b = q - q_f
        lift = heads["PU1:discharge"] - heads["PU1:suction"]
        found = [
            el.pump_state_problem("on", curve(), 1.0, "running", q, lift, margin),
            el.valve_state_problem(
                self.prv(), "open", q_b, heads["PR5:inlet"], heads["PR5:outlet"], RHO, margin, D, D
            ),
            el.valve_state_problem(
                self.fcv(),
                "active",
                q_f,
                heads["FC9:inlet"],
                heads["FC9:outlet"],
                RHO,
                margin,
                D,
                D,
                q_rel_tol=q_rel_tol,
            ),
        ]
        return [p for p in found if p]

    def problems(self, q: float) -> list[str]:
        """What breaks a rule at the closed-form answer (each inequality cleared by
        STATE_MARGIN), or puts the pump beyond its curve's data or the split near a Crane step."""
        found = self.rule_problems(q, self.heads(q))
        if not el.pump_in_curve_range(curve(), 1.0, q):
            found.append(f"the pump runs beyond its curve's data at {q}")
        q_b = q - self.fcv_setpoint
        if el.crane_step_distance(q_b / q) <= STEP_MARGIN:
            found.append(f"the split {q_b / q} is near a Crane step")
        return found

    def dead_branch_heads(self) -> tuple[float, float]:
        """T3:branch's EGL at the two zero-flow readings of its dead branch with PR5 closed and
        PU1 passing q_F alone (``element_laws.zero_flow_limits``: flow just leaving the branch,
        diverging from run_inlet, and just entering it, converging to run_outlet, each at a probe
        of ZERO_FLOW_PROBE × q_F, the supplying run leg carrying the probe). Each reading's offsets
        are taken from its combined port, so EGL(branch) = E_T + offset(branch) −
        offset(run_inlet)."""
        q_f = self.fcv_setpoint
        e_t = self.run_inlet_egl(q_f)
        delta = el.ZERO_FLOW_PROBE * q_f
        dead = self.tee_flows(q_f, 0.0)
        limits = el.zero_flow_limits("tee", TEE_ANGLE, dead, dict.fromkeys(dead, D), NU, "branch")
        heads = []
        probes = (
            {"run_inlet": q_f + delta, "branch": -delta, "run_outlet": -q_f},
            {"run_inlet": q_f, "branch": delta, "run_outlet": -q_f - delta},
        )
        for flows, (port, offset) in zip(probes, limits, strict=True):
            losses = el.branch_losses("tee", TEE_ANGLE, flows, dict.fromkeys(flows, D), NU)
            assert losses.combined_port == port
            assert losses.offsets["branch"] == offset
            heads.append(e_t + losses.offsets["branch"] - losses.offsets["run_inlet"])
        return heads[0], heads[1]

    def closed_prv_problems(self) -> list[str | None]:
        """PR5's closed rule (prvstatus in EGL form) at both zero-flow readings of T3's dead
        branch, its outlet at R7's head: what ``valve_state_problem`` says about 'closed' at each
        (None would mean closed holds there). With the outlet below h_set the rule takes a
        closed PRV active once its inlet exceeds h_set − margin, a bound on the inlet head alone:
        both readings above it put every head between them above it too."""
        return [
            el.valve_state_problem(
                self.prv(), "closed", 0.0, e_b, self.r7, RHO, el.STATE_MARGIN, D, D
            )
            for e_b in self.dead_branch_heads()
        ]

    def active_prv_excess(self) -> float:
        """Active, PR5 would hold its outlet at h_set(q_b) = p_set/(ρg) + v²/(2g) (z 0, v on L8),
        which R7 fixes at H_R7 + h_L8(q_b): q_b would solve h_L8(q_b) − v²/(2g) = p_set/(ρg) −
        H_R7. Returns the largest h_L8(q_b) − v²/(2g) − (p_set/(ρg) − H_R7) over a grid of q_b
        from 10⁻⁷ to 1 m³/s (127 m/s), negative when no flow satisfies it: L8 (5 m) loses less
        than one velocity head wherever its flow is turbulent (f L/D < 1), and far less than
        p_set/(ρg) − H_R7 anywhere, so R7 can never hold PR5's outlet at its setting."""
        gap = self.held_head(0.0) - self.r7
        grid = np.geomspace(1.0e-7, 1.0, 2001)
        return max(
            self.l8.head_loss(float(x), NU) - (self.held_head(float(x)) - self.held_head(0.0)) - gap
            for x in grid
        )

    def project(self) -> Project:
        c = curve()
        return make_project(
            "ref-prv-open-beyond-crane-tee",
            "A PRV beyond a Crane tee's branch, opened by its own rule",
            custom_fluid(FLUID_NAME, RHO, MU),
            [
                reservoir("R0", 0.0, self.r0),
                pump("PU1", 0.0, c.id),
                crane_tee("T3", 0.0),
                self.prv(),
                reservoir("R7", 0.0, self.r7),
                self.fcv(),
                reservoir("R11", 0.0, self.r11),
            ],
            [
                self.l2.connect("L2", "R0:port_1", "PU1:suction"),
                self.l4.connect("L4", "PU1:discharge", "T3:run_inlet"),
                self.l6.connect("L6", "T3:branch", "PR5:inlet"),
                self.l8.connect("L8", "PR5:outlet", "R7:port_1"),
                self.l10.connect("L10", "T3:run_outlet", "FC9:inlet"),
                self.l12.connect("L12", "FC9:outlet", "R11:port_1"),
            ],
            pump_library=[c],
        )


NETWORK_A = TeeLine(r7=25.0, prv_setting=290685.3604472477)
"""Network A exactly as the defect report gave it (R7 25 m, PR5 set at 290,685.36 Pa(g)): the
same laws put its pump at about 0.0523 m³/s, beyond its curve's last point (0.04 m³/s), where
the head is the end tangent's (design §2.2, PUMP_OUTSIDE_CURVE)."""


def prv_open_beyond_crane_tee() -> ReferenceCase:
    """Network A's shape with the pump inside its curve's data (module docstring): PR5 open,
    FC9 active, PU1 running at the root of the branch equation."""
    net = TeeLine()
    q = net.pump_flow()
    q_f = net.fcv_setpoint
    q_b = q - q_f
    problems = net.problems(q)
    if problems:
        raise ValueError(problems)
    if any(p is None for p in net.closed_prv_problems()):
        raise ValueError("PR5 closed would hold at a head the dead branch can have")
    if net.active_prv_excess() >= -el.STATE_MARGIN:
        raise ValueError("PR5 could be active")
    require_turbulent(
        NU, [(q, net.l2), (q, net.l4), (q_b, net.l6), (q_b, net.l8), (q_f, net.l10), (q_f, net.l12)]
    )
    egl = net.heads(q)
    velocity = {
        "PU1:suction": net.l2.velocity(q),
        "PU1:discharge": net.l4.velocity(q),
        "PR5:inlet": net.l6.velocity(q_b),
        "PR5:outlet": net.l8.velocity(q_b),
        "FC9:inlet": net.l10.velocity(q_f),
        "FC9:outlet": net.l12.velocity(q_f),
    }
    expected = Expected(
        density=RHO,
        dynamic_viscosity=MU,
        flows={"L2": q, "L4": q, "L6": q_b, "L8": q_b, "L10": q_f, "L12": q_f},
        egl=egl,
        pressures={key: dv.static_pressure(RHO, egl[key], 0.0, v) for key, v in velocity.items()},
        pumps={"PU1": {"status": "running", "operatingFlow": q, "operatingHead": net.pump_head(q)}},
        valves={"PR5": {"state": "open"}, "FC9": {"state": "active"}},
        flags=[{"code": "CONTROL_VALVE_SETPOINT_NOT_MET", "componentId": "PR5"}],
    )
    return ReferenceCase(
        name="prv_open_beyond_crane_tee",
        description=(
            "A pump feeds a Crane tee; the branch runs through a PRV to a tank below its "
            "setting, the run through an active FCV. Verifies that the PRV is open (its own "
            "rule opens it at every head the tee's branch could have with it closed) and the "
            "flows that follow (loose ends C, item I)."
        ),
        source=_source(
            "prv_open_beyond_crane_tee",
            "pump flow from the open PRV's branch equation by scipy.optimize.brentq; Crane "
            "tee K from fluids K_branch_diverging_Crane / K_run_diverging_Crane; ideal PRV "
            "and FCV; PCHIP pump curve; Darcy-Weisbach with Colebrook",
        ),
        project=net.project(),
        expected=expected,
    )


CASES: tuple[Callable[[], ReferenceCase], ...] = (prv_open_beyond_crane_tee,)
