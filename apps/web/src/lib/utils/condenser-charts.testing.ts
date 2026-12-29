/**
 * The condenser example's chart fixture (__fixtures__/condenser-charts.json, written by
 * apps/api/tests/fixtures/condenser_charts.py through the real API, `pnpm gen:types`;
 * docs/proposals/open-defects-2.md §2 C1 and X, §3 C2 and C3): each case's project, its members
 * as the Pumps together card takes them, and its recorded answers. Nothing here computes a value:
 * the responses are the API's.
 */
import type {
	Flag,
	Project,
	PumpGroupCurveResponse,
	PumpResult,
	Scenario,
	SystemCurveResponse
} from '$lib/api/types';
import fixture from './__fixtures__/condenser-charts.json';
import { ratedCurveRange } from './pump-chart';
import type { GroupMemberInput } from './pump-group-chart';

/** The cases recorded (condenser_charts.py's CASES). */
export type CondenserCase = 'base' | 'winter' | 'basin15' | 'p6off' | 'single24';

interface Recorded {
	edits: { componentId: string; field: string; value: unknown }[];
	/** The case's solver options over the example's (single24: tolerance 1e-12, the recorder's). */
	solverOptions?: Partial<Project['settings']['solverOptions']>;
	scenarios?: Scenario[];
	scenarioId: string | null;
	memberIds: string[];
	pumpResults?: Record<string, PumpResult>;
	flags?: Flag[];
	groupCurve?: PumpGroupCurveResponse;
	systemCurve?: PumpGroupCurveResponse;
	pumpSystemCurve?: SystemCurveResponse;
}

const cases = fixture.cases as unknown as Record<CondenserCase, Recorded>;

/** The example as shipped, as the fixture was recorded from it (utils/examples.ts). */
export const condenserProject = (): Project => structuredClone(fixture.project) as Project;

/** The case's project: the shipped one with the case's edits, solver options and scenarios. */
export function condenserCaseProject(name: CondenserCase): Project {
	const c = cases[name];
	const project = condenserProject();
	for (const e of c.edits) {
		const component = project.components.find((x) => x.id === e.componentId)!;
		(component as unknown as Record<string, unknown>)[e.field] = e.value;
	}
	if (c.solverOptions)
		project.settings.solverOptions = { ...project.settings.solverOptions, ...c.solverOptions };
	if (c.scenarios) project.scenarios = structuredClone(c.scenarios);
	return project;
}

/** The case as recorded: its scenario solved, members and answers. */
export function condenserCase(name: CondenserCase): Recorded {
	return structuredClone(cases[name]);
}

/** The case's members as the card takes them (its PumpResults and flags as solved), in slots. */
export function condenserMembers(name: CondenserCase): GroupMemberInput[] {
	const c = cases[name];
	const project = condenserCaseProject(name);
	return c.memberIds.map((id, slot) => {
		const pump = project.components.find((x) => x.id === id)!;
		return {
			id,
			name: pump.name,
			result: structuredClone(c.pumpResults![id]!),
			ratedRange: ratedCurveRange(project, id),
			curveId: pump.type === 'pump' ? pump.curveId : null,
			slot,
			flags: (c.flags ?? []).filter((f) => f.componentId === id)
		};
	});
}

/**
 * The base case's group system curve as an API deployed before C2 (open-defects-2.md §3) answers
 * it: the same points, its system duty check not agreeing on the vertical part, in that API's
 * words (this fixture as recorded from 593378d's API, at 63184ca). The web relays whichever
 * verdict the API gives, so its words for this one stay tested.
 */
export function baseBeforeC2(): PumpGroupCurveResponse {
	const system = structuredClone(cases.base.systemCurve!);
	system.systemDutyCheck = {
		agrees: false,
		head: null,
		message:
			"the rest of the network with the station's flow 5.67812 m³/s forced from S to D has no rise (the rise across the station is undetermined: at this flow FCV 'F2' passes exactly its setpoint flow, so the valve could also hold it throttled, with any rise across the station at or above 24.6265 m (with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the station), so the group system curve is not shown to pass through the duty"
	};
	return system;
}

/**
 * The corpus's fuzzaf_20590: its 'both' point's openHead, m, at 0.0166315 m³/s, where its pump's
 * shutoff head is 17.19 m (the API at the B-bounds build, docs/proposals/solver-limits.md §10):
 * a head of the state that shows any head holding, far above every head the chart draws.
 */
export const FAR_OPEN_HEAD = 14272.19876615001;

/**
 * single24's system curve of P1 as an API answers where every head holds at P1's flow
 * (docs/proposals/solver-limits.md §6.2 B1-2, B1-4: a floor equal to the flow limit,
 * openHeadBound 'both'). Made up from the recorded one, since no condenser case has such a
 * point: the point at F1's setpoint, where P1 runs, says any head holds there, its openHead
 * `openHead`; every flow below it is below the floor and every flow above beyond the limit, each
 * in the API's words for that code (system_curve.py), quoting the point's flow.
 */
export function anyHeadCurve(openHead = FAR_OPEN_HEAD): SystemCurveResponse {
	const curve = structuredClone(cases.single24.pumpSystemCurve!);
	const foot = curve.points.find((p) => p.reason === 'valve_at_switch')!;
	for (const p of curve.points) {
		if (p.flow >= foot.flow) continue;
		Object.assign(p, {
			head: null,
			converged: false,
			npshAvailable: null,
			reason: 'below_floor',
			componentIds: ['K1'],
			assignedFlowNodeIds: ['D1'],
			limitFlow: foot.flow,
			passedFlow: 0,
			message:
				"no steady state carries this flow: every way from the pump's suction to its discharge, through the network or a reservoir or reference node, passes check valve 'K1', which passes no flow that way (a check valve passes no reverse flow), and with the flows of assigned-flow node(s) 'D1', which take or supply their flows whatever the pressure, the pump must pass at least 0.953924 m³/s"
		});
	}
	Object.assign(foot, {
		reason: 'valve_at_switch',
		componentIds: ['F1', 'K1'],
		openHead,
		openHeadBound: 'both',
		message: `the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: throttled, FCV 'F1' (passing exactly its setpoint flow) could hold any head across the pump at or above ${Number(openHead.toPrecision(6))} m, and closed, check valve 'K1' (passing no flow, with it open at zero flow) any at or below it (an FCV passes neither reverse flow nor more than its setpoint; a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the pump`
	});
	return curve;
}

/**
 * The base case's group system curve as an API answers where every rise holds at the duty's flow
 * (solver-limits.md §6.2; made up from the recorded one, as anyHeadCurve): the duty's point says
 * any rise holds there, its openHead `openHead`; every flow below it is below the floor and every
 * flow above beyond the limit; the system duty check agrees on any rise (pump_groups._on_vertical,
 * in its words for 'both').
 */
export function anyRiseSystem(openHead = FAR_OPEN_HEAD): PumpGroupCurveResponse {
	const system = structuredClone(cases.base.systemCurve!);
	const duty = system.systemPoints.find((p) => p.isDuty)!;
	for (const p of system.systemPoints) {
		if (p.flow >= duty.flow) continue;
		Object.assign(p, {
			head: null,
			converged: false,
			reason: 'below_floor',
			componentIds: ['K1'],
			assignedFlowNodeIds: ['D1'],
			limitFlow: duty.flow,
			passedFlow: 0,
			message:
				"no steady state carries this flow: every way from the station's inlet to its outlet, through the network or a reservoir or reference node, passes check valve 'K1', which passes no flow that way (a check valve passes no reverse flow), and with the flows of assigned-flow node(s) 'D1', which take or supply their flows whatever the pressure, the station must pass at least 5.67812 m³/s"
		});
	}
	const words = `the rise across the station is undetermined: at this flow, both the flow limit and its floor, any rise across the station holds: throttled, FCV 'F2' (passing exactly its setpoint flow) could hold any rise across the station at or above ${Number(openHead.toPrecision(6))} m, and closed, check valve 'K1' (passing no flow, with it open at zero flow) any at or below it (an FCV passes neither reverse flow nor more than its setpoint; a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the station`;
	Object.assign(duty, {
		componentIds: ['F2', 'K1'],
		openHead,
		openHeadBound: 'both',
		message: words
	});
	system.systemDutyCheck = {
		agrees: true,
		head: null,
		message: `the rest of the network with the station's flow 5.67812 m³/s forced from S to D leaves the rise undetermined at this flow (${words}): any rise holds there, and the solve's rise 31.4781 m is one of them: the group system curve passes through the duty on its vertical part`
	};
	return system;
}
