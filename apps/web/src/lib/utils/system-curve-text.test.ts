/**
 * Why a system-curve point has no head, told with names and display units. The points are
 * made-up test inputs shaped like the API's (POST /api/v1/system-curve): each message is the
 * API's wording for its case (solver/system_curve.py, as its tests write them out), with the
 * reason data that message quotes. Expected conversions are computed here from the unit
 * definitions.
 */
import { readableText } from './flag-text';
import { describe, expect, it } from 'vitest';
import type { Component, Port } from '../api/types';
import { projectWith } from '../testing/helpers';
import { systemCurvePoint } from '../testing/results';
import { systemPointNote, type SystemCurveTextContext } from './system-curve-text';
import { IMPERIAL_UNITS, SI_UNITS } from './units';

const IN = 0.0254;
const FT = 0.3048;
const GPM = (231 * IN ** 3) / 60; // m³/s
const sig4 = (v: number) => String(Number(v.toPrecision(4)));

const port = (id: string): Port => ({ id, nominalSize: 0.1, direction: 'bidirectional' });
const valve = (id: string, name: string, valveType: string): Component =>
	({
		type: 'valve',
		valveType,
		id,
		name,
		elevation: 0,
		status: 'active',
		...(['fcv', 'prv', 'psv'].includes(valveType) ? { setpoint: 0.02 } : {}),
		ports: [port('inlet'), port('outlet')]
	}) as Component;

/** Made-up names, so that every id told is visibly replaced by its name. */
const project = projectWith([
	{
		type: 'pump',
		id: 'PU',
		name: 'Booster pump',
		elevation: 0,
		curveId: 'C1',
		speed: 1,
		status: 'on',
		ports: [port('suction'), port('discharge')]
	},
	{
		type: 'pump',
		id: 'P2',
		name: 'Loop pump',
		elevation: 0,
		curveId: 'C1',
		speed: 1,
		status: 'on',
		ports: [port('suction'), port('discharge')]
	},
	valve('V', 'Flow limiter', 'fcv'),
	valve('V1', 'Second limiter', 'fcv'),
	valve('CV', 'Non-return valve', 'check'),
	valve('SC', 'Stop check', 'stop_check'),
	valve('PR', 'Pressure reducer', 'prv'),
	valve('PS', 'Back-pressure valve', 'psv'),
	valve('G', 'Isolation gate', 'gate'),
	{
		type: 'assigned_flow',
		id: 'D1',
		name: 'Process user',
		elevation: 0,
		flow: 0.004,
		ports: [port('port_1')]
	},
	{
		type: 'assigned_flow',
		id: 'D2',
		name: 'Wash bay',
		elevation: 0,
		flow: 0.002,
		ports: [port('port_1')]
	}
]);
const SI: SystemCurveTextContext = { project, units: SI_UNITS };
const US: SystemCurveTextContext = { project, units: IMPERIAL_UNITS };
/** The note that keeps the API's sentence: with names and display units, and as sent beside it. */
const keptNote = (message: string, context = SI) => {
	const text = readableText(message, context.project, context.units);
	return text === message ? { text } : { text, detail: message };
};

const FCV_RULE = 'an FCV passes neither reverse flow nor more than its flow setpoint';
const CHECK_RULE = 'a check valve passes no reverse flow';
const PRV_RULE =
	'a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting';
const PSV_RULE =
	'a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall below its setting';
const NO_WAY =
	"the flow has no way through: a side of the pump reaches no reservoir or reference node, nor the pump's other side, through elements that can open (every element but those closed by a status the user set)";

describe('a point with a head, or without a reason', () => {
	it('a point with a head has no note', () => {
		expect(
			systemPointNote(systemCurvePoint({ flow: 0.01, head: 12, converged: true }), SI)
		).toEqual({ text: '' });
	});

	it("keeps the API's sentence when the reason is null or not known here", () => {
		const message = "made-up reason with 'V' and 0.01 m³/s";
		for (const reason of [null, 'some_new_reason']) {
			const point = systemCurvePoint({
				flow: 0.01,
				message,
				reason: reason as never,
				componentIds: ['V']
			});
			expect(systemPointNote(point, SI)).toEqual(keptNote(message));
			expect(systemPointNote(point, US).text).toMatch(/^Made-up reason with “.+” and [\d.]+ gpm$/);
		}
	});
});

describe('no way through', () => {
	it('at zero flow: the head is undetermined; at any other flow: no steady state', () => {
		const zero = systemCurvePoint({
			flow: 0,
			reason: 'no_way_through',
			message: `${NO_WAY}; at zero flow the head across the pump is undetermined`
		});
		expect(systemPointNote(zero, SI)).toEqual({
			text: "At zero flow the head across the pump is undetermined: a side of the pump reaches no reservoir or reference node, nor the pump's other side, through elements that can open (every element but those closed by a status you set).",
			detail: zero.message
		});
		const flowing = systemCurvePoint({
			flow: 0.01,
			reason: 'no_way_through',
			message: `${NO_WAY}, so no steady state carries it`
		});
		expect(systemPointNote(flowing, SI).text).toMatch(
			/^No steady state carries this flow: a side of the pump reaches no reservoir/
		);
	});
});

describe('beyond the limit', () => {
	it('a check valve facing the pump passes no flow that way', () => {
		const point = systemCurvePoint({
			flow: 0.01,
			reason: 'beyond_limit',
			componentIds: ['CV'],
			limitFlow: 0,
			passedFlow: 0,
			message:
				"no steady state carries this flow: every way from the pump's discharge back to its suction, through the network or a reservoir or reference node, passes check valve 'CV', " +
				`which passes no flow that way (${CHECK_RULE})`
		});
		expect(systemPointNote(point, SI)).toEqual({
			text:
				"No steady state carries this flow: every way from the pump's discharge back to its suction, through the network or a reservoir or reference node, passes Non-return valve, " +
				`which passes no flow that way (${CHECK_RULE}).`,
			detail: point.message
		});
	});

	it('a series FCV: at most its setpoint, in the display unit', () => {
		const point = systemCurvePoint({
			flow: 0.03,
			reason: 'beyond_limit',
			componentIds: ['V'],
			limitFlow: 0.02,
			passedFlow: 0.02,
			message: `made-up: passes FCV 'V', which passes at most 0.02 m³/s that way (${FCV_RULE})`
		});
		expect(systemPointNote(point, SI).text).toContain(
			`passes Flow limiter, which passes at most 20 L/s that way (${FCV_RULE}).`
		);
		expect(systemPointNote(point, US).text).toContain(
			`which passes at most ${sig4(0.02 / GPM)} gpm that way`
		);
	});

	it('several elements, in the rules order of the API (FCV, PRV, PSV, check valve, pump)', () => {
		const point = systemCurvePoint({
			flow: 0.03,
			reason: 'beyond_limit',
			componentIds: ['SC', 'V', 'P2'],
			limitFlow: 0.02,
			passedFlow: 0.02,
			message: 'made-up'
		});
		expect(systemPointNote(point, SI).text).toContain(
			'passes Stop check, Flow limiter and Loop pump, which together pass at most 20 L/s that way ' +
				`(${FCV_RULE}; ${CHECK_RULE}; a pump passes no reverse flow, nor any flow against more than its shutoff head).`
		);
	});

	it('counting an assigned flow: what the cut passes and what the pump can pass', () => {
		const point = systemCurvePoint({
			flow: 0.016,
			reason: 'beyond_limit',
			componentIds: ['V1'],
			assignedFlowNodeIds: ['D1'],
			limitFlow: 0.014,
			passedFlow: 0.01,
			message: 'made-up'
		});
		expect(systemPointNote(point, SI).text).toBe(
			"No steady state carries this flow: every way from the pump's discharge back to its suction, through the network or a reservoir or reference node, passes Second limiter, " +
				`which passes at most 10 L/s that way (${FCV_RULE}), and with the flows of the assigned-flow node Process user, which takes or supplies its flow whatever the pressure, ` +
				'the pump can pass at most 14 L/s.'
		);
		// Both flows in the display unit.
		const us = systemPointNote(point, US).text;
		expect(us).toContain(`which passes at most ${sig4(0.01 / GPM)} gpm that way`);
		expect(us).toContain(`the pump can pass at most ${sig4(0.014 / GPM)} gpm.`);
		expect(us).not.toMatch(/L\/s|m³\/s/);
	});

	it('a negative limit: the reverse flow the pump would have to pass', () => {
		const point = systemCurvePoint({
			flow: 0,
			reason: 'beyond_limit',
			componentIds: ['V1'],
			assignedFlowNodeIds: ['D1', 'D2'],
			limitFlow: -0.005,
			passedFlow: 0.01,
			message: 'made-up'
		});
		expect(systemPointNote(point, US).text).toContain(
			'and with the flows of the assigned-flow nodes Process user and Wash bay, which take or supply ' +
				`their flows whatever the pressure, the pump would have to pass ${sig4(0.005 / GPM)} gpm in reverse: ` +
				'no forced flow from its suction to its discharge, zero included, has a steady state.'
		);
	});
});

describe('below the floor', () => {
	it('what only the pump can feed: the flow it must pass at least', () => {
		const point = systemCurvePoint({
			flow: 0.006,
			reason: 'below_floor',
			componentIds: ['CV'],
			assignedFlowNodeIds: ['D1'],
			limitFlow: 0.0125,
			passedFlow: 0,
			message: 'made-up'
		});
		expect(systemPointNote(point, SI).text).toBe(
			"No steady state carries this flow: every way from the pump's suction to its discharge, through the network or a reservoir or reference node, passes Non-return valve, " +
				`which passes no flow that way (${CHECK_RULE}), and with the flows of the assigned-flow node Process user, which takes or supplies its flow whatever the pressure, ` +
				'the pump must pass at least 12.5 L/s.'
		);
		// The least flow in the display unit.
		const us = systemPointNote(point, US).text;
		expect(us).toContain(`the pump must pass at least ${sig4(0.0125 / GPM)} gpm.`);
		expect(us).not.toMatch(/L\/s|m³\/s/);
	});
});

describe('no steady state found', () => {
	it('names the elements the rules close and the starts tried, in order', () => {
		const point = systemCurvePoint({
			flow: 0.02,
			reason: 'no_steady_state_found',
			componentIds: ['PR'],
			startsTried: ['previous_point', 'initial', 'initial_open'],
			message: 'made-up'
		});
		expect(systemPointNote(point, SI).text).toBe(
			'No steady state found that carries this flow: the status rules close Pressure reducer, which leaves a side of the pump with no way to a reservoir or reference node ' +
				`(${PRV_RULE}); none is found from the last converged point's solution, the network's initial state or that state with its control valves open.`
		);
	});

	it('with no element named, and from one start', () => {
		const point = systemCurvePoint({
			flow: 0.02,
			reason: 'no_steady_state_found',
			startsTried: ['initial'],
			message: 'made-up'
		});
		expect(systemPointNote(point, SI).text).toBe(
			"No steady state found that carries this flow: the status rules leave a side of the pump with no way to a reservoir or reference node; none is found from the network's initial state."
		);
	});
});

describe('an undetermined head', () => {
	it('closed off (at zero flow) and on a free level', () => {
		const closed = systemCurvePoint({
			flow: 0,
			reason: 'closed_off',
			componentIds: ['PR'],
			message: 'made-up'
		});
		expect(systemPointNote(closed, SI).text).toBe(
			'The head across the pump is undetermined at zero flow: Pressure reducer closes off a side of the pump, and no reservoir or reference node fixes the pressure in the part closed off.'
		);
		const two = systemCurvePoint({
			flow: 0.01,
			reason: 'closed_off',
			componentIds: ['PR', 'CV'],
			message: 'made-up'
		});
		expect(systemPointNote(two, SI).text).toBe(
			'The head across the pump is undetermined: Pressure reducer and Non-return valve close off a side of the pump, and no reservoir or reference node fixes the pressure in the part closed off.'
		);
		const none = systemCurvePoint({ flow: 0.01, reason: 'closed_off', message: 'made-up' });
		expect(systemPointNote(none, SI).text).toContain(
			'undetermined: a side of the pump is closed off, and'
		);
		const free = systemCurvePoint({
			flow: 0,
			reason: 'free_level',
			componentIds: ['PR'],
			message: 'made-up'
		});
		expect(systemPointNote(free, SI).text).toBe(
			'The head across the pump is undetermined: a side of the pump, closed off by Pressure reducer, is in a part of the network that carries flow but reaches no reservoir or reference node, so nothing fixes its pressure level.'
		);
		const freeNone = systemCurvePoint({ flow: 0, reason: 'free_level', message: 'made-up' });
		expect(systemPointNote(freeNone, SI).text).toContain(
			'undetermined: a side of the pump is in a part'
		);
	});

	it('a control valve at its switch: the open head and its side, in the display unit', () => {
		const head = 12.3456;
		const message =
			"the head across the pump is undetermined: at this flow FCV 'V' passes exactly its setpoint flow, so the valve could also hold it throttled, with any head across the pump at or above 12.3456 m (with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the pump";
		const point = systemCurvePoint({
			flow: 0.02,
			reason: 'valve_at_switch',
			componentIds: ['V'],
			openHead: head,
			openHeadBound: 'lower',
			message
		});
		expect(systemPointNote(point, SI)).toEqual({
			text:
				'The head across the pump is undetermined: at this flow Flow limiter passes exactly its flow setpoint, so it could also hold the flow throttled, ' +
				'with any head across the pump at or above 12.35 m (its head with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the pump.',
			detail: message
		});
		expect(systemPointNote(point, US).text).toContain(`at or above ${sig4(head / FT)} ft`);
		const below = { ...point, openHeadBound: 'upper' as const, componentIds: ['PR'] };
		expect(systemPointNote(below, SI).text).toContain(
			'at this flow Pressure reducer has the pressure at its outlet at its setting, so it could also hold the flow throttled, with any head across the pump at or below 12.35 m'
		);
		const psv = { ...point, componentIds: ['PS'] };
		expect(systemPointNote(psv, SI).text).toContain(
			'Back-pressure valve has the pressure at its inlet at its setting'
		);
	});
});

// docs/proposals/loose-ends.md §2 SC-3: at the flow limit, every element across the cut passes
// no flow (a check valve, an FCV with nothing to pass), and closed it could hold any higher head.
// The API reuses valve_at_switch with the same data as a valve at its switch (one id, openHead,
// openHeadBound 'lower'), so its sentence says which (system_curve.py _closed_at_limit). The
// messages are the API's wording for each case, as `_closed_at_limit` and `_switch_message` write
// it; the first pair is the API's answer for one FCV at both of its limit points
// (tests/unit/test_system_curve_limit_points.py `_floor`: V1 at its setpoint at the floor, 15 L/s,
// and passing nothing at the limit, 20 L/s), with V1 renamed V here.
describe('at the flow limit, every element across the cut passing no flow (loose-ends.md SC-3)', () => {
	const API = {
		check:
			"the head across the pump is undetermined: at this flow, the flow limit, check valve 'CV' passes no flow (a check valve passes no reverse flow), so it could also be closed, with any head across the pump at or above 1.20091 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump",
		fcvNothing:
			"the head across the pump is undetermined: at this flow, the flow limit, FCV 'V' passes no flow (an FCV passes neither reverse flow nor more than its setpoint), so it could also be closed, with any head across the pump at or above 1.20091 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump",
		fcvSetpoint:
			"the head across the pump is undetermined: at this flow FCV 'V' passes exactly its setpoint flow, so the valve could also hold it throttled, with any head across the pump at or below 0.604656 m (with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the pump",
		two: "the head across the pump is undetermined: at this flow, the flow limit, check valve 'CV' and FCV 'V' pass no flow (an FCV passes neither reverse flow nor more than its setpoint; a check valve passes no reverse flow), so they could also be closed, with any head across the pump at or above 1.20091 m (with them open at zero flow), and no reservoir or reference node fixes the pressure between them and the pump",
		pump: "the head across the pump is undetermined: at this flow, the flow limit, pump 'P2' passes no flow (a pump passes no reverse flow, nor any flow against more than its shutoff head), so it could also be closed, with any head across the pump at or above 46.2009 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump",
		station:
			"the rise across the station is undetermined: at this flow, the flow limit, check valve 'CV' passes no flow (a check valve passes no reverse flow), so it could also be closed, with any rise across the station at or above 1.20091 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the station"
	};
	const head = 1.2009147309991164;
	const atLimit = (componentIds: string[], message: string, openHead = head) =>
		systemCurvePoint({
			flow: 0.02,
			reason: 'valve_at_switch',
			componentIds,
			openHead,
			openHeadBound: 'lower',
			message
		});

	it('a check valve: it passes no flow, so it could also be closed, any head at or above the open head holding', () => {
		const point = atLimit(['CV'], API.check);
		expect(systemPointNote(point, SI)).toEqual({
			text:
				'The head across the pump is undetermined: at this flow, the flow limit, Non-return valve passes no flow ' +
				`(${CHECK_RULE}), so it could also be closed, with any head across the pump at or above 1.201 m ` +
				'(with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump.',
			detail: API.check
		});
		expect(systemPointNote(point, US).text).toContain(`at or above ${sig4(head / FT)} ft`);
		// A stop-check valve is a check valve to the rules (status.RULES).
		expect(systemPointNote(atLimit(['SC'], API.check), SI).text).toContain(
			`Stop check passes no flow (${CHECK_RULE}), so it could also be closed`
		);
	});

	it('an FCV passing nothing at the limit is told apart from the same FCV at its setpoint by the API’s sentence', () => {
		const nothing = systemPointNote(atLimit(['V'], API.fcvNothing), SI);
		expect(nothing).toEqual({
			text:
				'The head across the pump is undetermined: at this flow, the flow limit, Flow limiter passes no flow ' +
				`(${FCV_RULE}), so it could also be closed, with any head across the pump at or above 1.201 m ` +
				'(with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump.',
			detail: API.fcvNothing
		});
		expect(nothing.text).not.toContain('passes exactly its flow setpoint');
		// The same valve at its setpoint, the floor's point: the data alike but for the bound.
		const setpoint = systemCurvePoint({
			flow: 0.015,
			reason: 'valve_at_switch',
			componentIds: ['V'],
			openHead: 0.6046563085535155,
			openHeadBound: 'upper',
			message: API.fcvSetpoint
		});
		expect(systemPointNote(setpoint, SI).text).toBe(
			'The head across the pump is undetermined: at this flow Flow limiter passes exactly its flow setpoint, so it could also hold the flow throttled, ' +
				'with any head across the pump at or below 0.6047 m (its head with the valve fully open), and no reservoir or reference node fixes the pressure between the valve and the pump.'
		);
	});

	it('several elements, or a pump: the plural, and each kind’s rule in the API’s order', () => {
		expect(systemPointNote(atLimit(['CV', 'V'], API.two), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, the flow limit, Non-return valve and Flow limiter pass no flow ' +
				`(${FCV_RULE}; ${CHECK_RULE}), so they could also be closed, with any head across the pump at or above 1.201 m ` +
				'(with them open at zero flow), and no reservoir or reference node fixes the pressure between them and the pump.'
		);
		expect(systemPointNote(atLimit(['P2'], API.pump, 46.2009), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, the flow limit, Loop pump passes no flow ' +
				'(a pump passes no reverse flow, nor any flow against more than its shutoff head), so it could also be closed, ' +
				'with any head across the pump at or above 46.2 m (with it open at zero flow), and no reservoir or reference node ' +
				'fixes the pressure between it and the pump.'
		);
	});

	it('in a station’s words: its rise, and the station', () => {
		expect(systemPointNote(atLimit(['CV'], API.station), { ...SI, subject: 'station' }).text).toBe(
			'The rise across the station is undetermined: at this flow, the flow limit, Non-return valve passes no flow ' +
				`(${CHECK_RULE}), so it could also be closed, with any rise across the station at or above 1.201 m ` +
				'(with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the station.'
		);
	});

	it("keeps the API's sentence when the data is not as the case needs", () => {
		for (const point of [
			// Not the bound the case states ('lower' always), no open head, an element of no rule.
			{ ...atLimit(['CV'], API.check), openHeadBound: 'upper' as const },
			atLimit(['CV'], API.check, null as unknown as number),
			atLimit(['G'], API.check),
			atLimit(['X9'], API.check),
			atLimit([], API.check)
		]) {
			expect(systemPointNote(point, SI)).toEqual(keptNote(API.check));
		}
	});

	// A PRV or PSV active at its setting, passing no flow, is one of the elements too (the skeptics'
	// review of 2026-11-28): the API says so in its sentence's last words, as system_curve.py
	// `_closed_at_limit` writes them (tests/unit/test_system_curve_closed_at_limit.py `_at_setting`),
	// with the open head the head as solved. The first is the API's answer for the skeptics' network
	// B, its PRV renamed PR.
	const SETTING = {
		prv: "the head across the pump is undetermined: at this flow, the flow limit, PRV 'PR' passes no flow (a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting), so it could also be closed, with any head across the pump at or above -8.58149 m (with it at its setting, passing no flow), and no reservoir or reference node fixes the pressure between it and the pump",
		two: "the head across the pump is undetermined: at this flow, the flow limit, PRV 'PR' and PSV 'PS' pass no flow (a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting; a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall below its setting), so they could also be closed, with any head across the pump at or above 7.34537 m (with them at their settings, passing no flow), and no reservoir or reference node fixes the pressure between them and the pump",
		mixed:
			"the head across the pump is undetermined: at this flow, the flow limit, check valve 'CV' and PRV 'PR' pass no flow (a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting; a check valve passes no reverse flow), so they could also be closed, with any head across the pump at or above 7.34537 m (with check valve 'CV' open at zero flow and PRV 'PR' at its setting, passing no flow), and no reservoir or reference node fixes the pressure between them and the pump"
	};

	it('a PRV or PSV at its setting, passing no flow: told so, the open head the head as solved', () => {
		const prv = atLimit(['PR'], SETTING.prv, -8.581487944572743);
		expect(systemPointNote(prv, SI)).toEqual({
			text:
				'The head across the pump is undetermined: at this flow, the flow limit, Pressure reducer passes no flow ' +
				`(${PRV_RULE}), so it could also be closed, with any head across the pump at or above -8.581 m ` +
				'(with it at its setting, passing no flow), and no reservoir or reference node fixes the pressure between it and the pump.',
			detail: SETTING.prv
		});
		expect(systemPointNote(atLimit(['PR', 'PS'], SETTING.two, 7.345365407568966), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, the flow limit, Pressure reducer and Back-pressure valve pass no flow ' +
				`(${PRV_RULE}; ${PSV_RULE}), so they could also be closed, with any head across the pump at or above 7.345 m ` +
				'(with them at their settings, passing no flow), and no reservoir or reference node fixes the pressure between them and the pump.'
		);
		// Some open at zero flow and some at their settings: the API's sentence, which names each.
		expect(systemPointNote(atLimit(['CV', 'PR'], SETTING.mixed, 7.345365407568966), SI)).toEqual(
			keptNote(SETTING.mixed)
		);
		// At its setting, by the API's words, but an element of another kind in the project: the
		// API's sentence.
		const check = SETTING.prv.replace("PRV 'PR'", "check valve 'CV'");
		expect(systemPointNote(atLimit(['CV'], check, -8.581487944572743), SI)).toEqual(
			keptNote(check)
		);
	});

	it("keeps the API's sentence when it says neither case's words (the published reason states them)", () => {
		// The skeptics' rewording of the first 1.6.3 build: an FCV passing nothing at the limit, in
		// words that are neither the limit case's nor a valve at its switch's, is not told as a valve
		// passing exactly its flow setpoint (which it does not); the API's sentence is kept.
		const reworded = API.fcvNothing.replace(
			'at this flow, the flow limit, ',
			'at this flow (the flow limit), '
		);
		expect(systemPointNote(atLimit(['V'], reworded), SI)).toEqual(keptNote(reworded));
		const switchWords = API.fcvSetpoint.replace('could also hold it throttled', 'may throttle');
		const atSwitch = systemCurvePoint({
			flow: 0.015,
			reason: 'valve_at_switch',
			componentIds: ['V'],
			openHead: 0.6046563085535155,
			openHeadBound: 'upper',
			message: switchWords
		});
		expect(systemPointNote(atSwitch, SI)).toEqual(keptNote(switchWords));
	});
});

// docs/proposals/solver-limits.md §6.2 B1-3: at the floor, every element across the floor's cut
// passes no flow, and closed it could hold any lower head ('upper'), the mirror of SC-3's words at
// the flow limit. The first message is the API's answer for its overflow network
// (tests/unit/test_system_curve_bounds.py `_overflow`: check valve CV between the pump's discharge
// tee and a reservoir, D1's demand the floor), the station's its group system curve's duty point.
describe('at the floor, every element across the cut passing no flow (solver-limits.md §6.2 B1-3)', () => {
	const API = {
		check:
			"the head across the pump is undetermined: at this flow, the floor, check valve 'CV' passes no flow (a check valve passes no reverse flow), so it could also be closed, with any head across the pump at or below 60.491 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump",
		station:
			"the rise across the station is undetermined: at this flow, the floor, check valve 'CV' passes no flow (a check valve passes no reverse flow), so it could also be closed, with any rise across the station at or below 60.491 m (with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the station",
		prv: "the head across the pump is undetermined: at this flow, the floor, PRV 'PR' passes no flow (a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting), so it could also be closed, with any head across the pump at or below 12.3457 m (with it at its setting, passing no flow), and no reservoir or reference node fixes the pressure between it and the pump"
	};
	const head = 60.49096391169999;
	const atFloor = (componentIds: string[], message: string, openHead = head) =>
		systemCurvePoint({
			flow: 0.0125,
			reason: 'valve_at_switch',
			componentIds,
			openHead,
			openHeadBound: 'upper',
			message
		});

	it('a check valve: it passes no flow, so it could also be closed, any head at or below the open head holding', () => {
		expect(systemPointNote(atFloor(['CV'], API.check), SI)).toEqual({
			text:
				'The head across the pump is undetermined: at this flow, the floor, Non-return valve passes no flow ' +
				`(${CHECK_RULE}), so it could also be closed, with any head across the pump at or below 60.49 m ` +
				'(with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the pump.',
			detail: API.check
		});
		expect(systemPointNote(atFloor(['CV'], API.check), US).text).toContain(
			`at or below ${sig4(head / FT)} ft`
		);
	});

	it('in a station’s words, and a PRV at its setting', () => {
		expect(systemPointNote(atFloor(['CV'], API.station), { ...SI, subject: 'station' }).text).toBe(
			'The rise across the station is undetermined: at this flow, the floor, Non-return valve passes no flow ' +
				`(${CHECK_RULE}), so it could also be closed, with any rise across the station at or below 60.49 m ` +
				'(with it open at zero flow), and no reservoir or reference node fixes the pressure between it and the station.'
		);
		expect(systemPointNote(atFloor(['PR'], API.prv, 12.345678), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, the floor, Pressure reducer passes no flow ' +
				`(${PRV_RULE}), so it could also be closed, with any head across the pump at or below 12.35 m ` +
				'(with it at its setting, passing no flow), and no reservoir or reference node fixes the pressure between it and the pump.'
		);
	});

	it("keeps the API's sentence when the data is not as the case needs", () => {
		for (const point of [
			// The floor's bound is 'upper' always; no open head; an element of no rule; an unknown id.
			{ ...atFloor(['CV'], API.check), openHeadBound: 'lower' as const },
			{ ...atFloor(['CV'], API.check), openHeadBound: 'both' as const },
			atFloor(['CV'], API.check, null as unknown as number),
			atFloor(['G'], API.check),
			atFloor(['X9'], API.check),
			atFloor([], API.check)
		]) {
			expect(systemPointNote(point, SI)).toEqual(keptNote(API.check));
		}
	});
});

// docs/proposals/solver-limits.md §6.2 B1-2, B1-4: at a floor equal to the flow limit, the limit's
// cut shows every head at or above openHead holding and the floor's every head at or below it,
// from one state, so any head holds (openHeadBound 'both'). Each side is an FCV at its switch,
// throttled, or the cut's elements passing nothing, closed (system_curve.py `_side_ray`,
// `_both_ways`). The messages are the API's answers for its test networks, the ids renamed to
// this project's: H2 (`test_system_curve_closed_at_limit._floor_at_the_limit`, check valves V1
// and CVa, here CV and SC), the two FCVs held open together (`_floor(suction_fcv=0.015)`, VS and
// V1, here V and V1), the corpus's fuzzaf_20474 (check valve CV8 and pump PU7, here CV and P2);
// the last two shapes are made up in the API's words (two elements on one side; a PRV at its
// setting).
describe('a floor equal to the flow limit, any head holding (solver-limits.md §6.2 B1-2, B1-4)', () => {
	const API = {
		checks:
			"the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: closed, check valve 'CV' (passing no flow, with it open at zero flow) could hold any head across the pump at or above 1.20091 m, and closed, check valve 'SC' (passing no flow, with it open at zero flow) any at or below it (a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the pump",
		fcvs: "the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: throttled, FCV 'V' (passing exactly its setpoint flow) could hold any head across the pump at or above 0.951464 m, and throttled, FCV 'V1' (passing exactly its setpoint flow) any at or below it (an FCV passes neither reverse flow nor more than its setpoint), and no reservoir or reference node fixes the pressure between them and the pump",
		pump: "the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: closed, check valve 'CV' (passing no flow, with it open at zero flow) could hold any head across the pump at or above -0.998134 m, and closed, pump 'P2' (passing no flow, with it open at zero flow) any at or below it (a check valve passes no reverse flow; a pump passes no reverse flow, nor any flow against more than its shutoff head), and no reservoir or reference node fixes the pressure between them and the pump",
		station:
			"the rise across the station is undetermined: at this flow, both the flow limit and its floor, any rise across the station holds: closed, check valve 'CV' (passing no flow, with it open at zero flow) could hold any rise across the station at or above 1.20091 m, and closed, check valve 'SC' (passing no flow, with it open at zero flow) any at or below it (a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the station",
		two: "the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: throttled, FCV 'V' (passing exactly its setpoint flow) could hold any head across the pump at or above 7.34537 m, and closed, check valve 'CV' and pump 'P2' (passing no flow, with them open at zero flow) any at or below it (an FCV passes neither reverse flow nor more than its setpoint; a check valve passes no reverse flow; a pump passes no reverse flow, nor any flow against more than its shutoff head), and no reservoir or reference node fixes the pressure between them and the pump",
		setting:
			"the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: closed, check valve 'CV' (passing no flow, with it open at zero flow) could hold any head across the pump at or above 7.34537 m, and closed, PRV 'PR' (passing no flow, with it at its setting, passing no flow) any at or below it (a PRV passes no reverse flow, and no flow while the pressure its outlet side needs is above its setting; a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the pump"
	};
	const PUMP_RULE =
		'a pump passes no reverse flow, nor any flow against more than its shutoff head';
	const both = (componentIds: string[], message: string, openHead: number) =>
		systemCurvePoint({
			flow: 0.02,
			reason: 'valve_at_switch',
			componentIds,
			openHead,
			openHeadBound: 'both',
			message
		});

	it('two check valves, each closed: any head holds, in names and display units', () => {
		const point = both(['CV', 'SC'], API.checks, 1.2009147309993544);
		expect(systemPointNote(point, SI)).toEqual({
			text:
				'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
				'closed, Non-return valve (passing no flow, with it open at zero flow) could hold any head across the pump at or above 1.201 m, ' +
				`and closed, Stop check (passing no flow, with it open at zero flow) any at or below it (${CHECK_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the pump.',
			detail: API.checks
		});
		expect(systemPointNote(point, US).text).toContain(
			`at or above ${sig4(1.2009147309993544 / FT)} ft`
		);
	});

	it('two FCVs, each throttled at its setpoint; a check valve and a pump; a station', () => {
		expect(systemPointNote(both(['V', 'V1'], API.fcvs, 0.951464421023104), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
				'throttled, Flow limiter (passing exactly its flow setpoint) could hold any head across the pump at or above 0.9515 m, ' +
				`and throttled, Second limiter (passing exactly its flow setpoint) any at or below it (${FCV_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the pump.'
		);
		expect(systemPointNote(both(['CV', 'P2'], API.pump, -0.998134438780113), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
				'closed, Non-return valve (passing no flow, with it open at zero flow) could hold any head across the pump at or above -0.9981 m, ' +
				`and closed, Loop pump (passing no flow, with it open at zero flow) any at or below it (${CHECK_RULE}; ${PUMP_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the pump.'
		);
		expect(
			systemPointNote(both(['CV', 'SC'], API.station, 1.2009147309993544), {
				...SI,
				subject: 'station'
			}).text
		).toBe(
			'The rise across the station is undetermined: at this flow, both the flow limit and its floor, any rise across the station holds: ' +
				'closed, Non-return valve (passing no flow, with it open at zero flow) could hold any rise across the station at or above 1.201 m, ' +
				`and closed, Stop check (passing no flow, with it open at zero flow) any at or below it (${CHECK_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the station.'
		);
	});

	it('two elements on one side, and a PRV at its setting', () => {
		expect(systemPointNote(both(['CV', 'P2', 'V'], API.two, 7.345365407568966), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
				'throttled, Flow limiter (passing exactly its flow setpoint) could hold any head across the pump at or above 7.345 m, ' +
				`and closed, Non-return valve and Loop pump (passing no flow, with them open at zero flow) any at or below it (${FCV_RULE}; ${CHECK_RULE}; ${PUMP_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the pump.'
		);
		expect(systemPointNote(both(['CV', 'PR'], API.setting, 7.345365407568966), SI).text).toBe(
			'The head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: ' +
				'closed, Non-return valve (passing no flow, with it open at zero flow) could hold any head across the pump at or above 7.345 m, ' +
				`and closed, Pressure reducer (passing no flow, with it at its setting, passing no flow) any at or below it (${PRV_RULE}; ${CHECK_RULE}), ` +
				'and no reservoir or reference node fixes the pressure between them and the pump.'
		);
	});

	it("keeps the API's sentence when the data or the words are not as the case needs", () => {
		const reworded = API.checks.replace(' could hold any ', ' may hold any ');
		const throttledCheck = API.fcvs.replace("FCV 'V' (", "FCV 'CV' (");
		for (const [point, sentence] of [
			// Not 'both'; no open head; an id on neither side, on both, or of no rule; reworded.
			[{ ...both(['CV', 'SC'], API.checks, 1.2), openHeadBound: 'lower' as const }, API.checks],
			[both(['CV', 'SC'], API.checks, Number.NaN), API.checks],
			[both(['CV', 'SC', 'G'], API.checks, 1.2), API.checks],
			[both(['CV'], API.checks, 1.2), API.checks],
			[
				both(['CV', 'SC'], API.checks.replace("'SC'", "'CV'"), 1.2),
				API.checks.replace("'SC'", "'CV'")
			],
			[
				both(['G', 'SC'], API.checks.replace("'CV'", "'G'"), 1.2),
				API.checks.replace("'CV'", "'G'")
			],
			[both(['CV', 'SC'], reworded, 1.2), reworded],
			// A throttled side's element must be an FCV in the project.
			[both(['CV', 'V1'], throttledCheck, 1.2), throttledCheck],
			// At its setting, an element that is no PRV or PSV.
			[
				both(['CV', 'SC'], API.setting.replace("PRV 'PR'", "check valve 'SC'"), 1.2),
				API.setting.replace("PRV 'PR'", "check valve 'SC'")
			]
		] as const) {
			expect(systemPointNote(point, SI)).toEqual(keptNote(sentence));
		}
		// In a pump's words, told for a station: the API's sentence.
		expect(
			systemPointNote(both(['CV', 'SC'], API.checks, 1.2), { ...SI, subject: 'station' })
		).toEqual(keptNote(API.checks));
	});
});

describe('not converged, not computed', () => {
	it("tells the outer loop's words with names and display units", () => {
		const point = systemCurvePoint({
			flow: 0.01,
			reason: 'not_converged',
			componentIds: ['V1'],
			message:
				"not converged: in these statuses only FCV 'V1' can connect assigned-flow node(s) 'D1' to a reservoir or reference node, and they take 0.01 m³/s through it, more than its setpoint (0.005 m³/s)"
		});
		expect(systemPointNote(point, SI)).toEqual({
			text: 'Its solve did not converge. In these statuses only FCV “Second limiter” can connect assigned-flow node(s) “Process user” to a reservoir or reference node, and they take 10 L/s through it, more than its setpoint (5 L/s).',
			detail: point.message
		});
		expect(systemPointNote(point, US).text).toContain(
			`they take ${sig4(0.01 / GPM)} gpm through it, more than its setpoint (${sig4(0.005 / GPM)} gpm).`
		);
	});

	it('not computed: the time ran out', () => {
		const point = systemCurvePoint({
			flow: 0.01,
			reason: 'not_computed',
			message: "not computed: the request's time budget of 45 s ran out"
		});
		expect(systemPointNote(point, SI)).toEqual({
			text: 'Not computed: the time allowed for the calculation ran out before this point was solved.',
			detail: point.message
		});
	});
});

describe("the API's sentence is kept when the data is not as its code needs", () => {
	const kept = [
		// No element across the cut, or one this project does not have (no kind, so no rule).
		{ reason: 'beyond_limit', limitFlow: 0.02, passedFlow: 0.02 },
		{ reason: 'beyond_limit', componentIds: ['X9'], limitFlow: 0.02, passedFlow: 0.02 },
		// An element whose kind has no closing rule (an isolation valve), or a missing number.
		{ reason: 'beyond_limit', componentIds: ['G'], limitFlow: 0.02, passedFlow: 0.02 },
		{ reason: 'beyond_limit', componentIds: ['V'], limitFlow: null, passedFlow: 0.02 },
		// A floor without assigned flows (the API's floors always count some).
		{ reason: 'below_floor', componentIds: ['CV'], limitFlow: 0.01, passedFlow: 0 },
		{ reason: 'no_steady_state_found', componentIds: ['PR'], startsTried: [] },
		{ reason: 'no_steady_state_found', componentIds: ['PR'], startsTried: ['somewhere'] },
		{ reason: 'no_steady_state_found', componentIds: ['G'], startsTried: ['initial'] },
		{ reason: 'valve_at_switch', componentIds: ['G'], openHead: 1, openHeadBound: 'lower' },
		{ reason: 'valve_at_switch', componentIds: ['V'], openHead: null, openHeadBound: 'lower' },
		{ reason: 'valve_at_switch', componentIds: ['V'], openHead: 1, openHeadBound: null },
		{ reason: 'valve_at_switch', componentIds: ['V', 'V1'], openHead: 1, openHeadBound: 'upper' },
		// A not-converged message not in the API's form.
		{ reason: 'not_converged', componentIds: ['V1'] }
	] as const;
	for (const fields of kept) {
		it(JSON.stringify(fields), () => {
			const point = systemCurvePoint({
				flow: 0.01,
				message: 'made-up: the reason in words',
				...(fields as object)
			});
			expect(systemPointNote(point, SI)).toEqual(keptNote('made-up: the reason in words'));
		});
	}
});

describe('kinds from the project as solved', () => {
	it("each element's rule is chosen by its kind in the project solved, names from the labels", () => {
		// Solved as a check valve; renamed since (names are the labels' project).
		const solved = projectWith([valve('CV', 'Old name', 'check')]);
		const renamed = projectWith([valve('CV', 'New name', 'fcv')]);
		const point = systemCurvePoint({
			flow: 0.01,
			reason: 'beyond_limit',
			componentIds: ['CV'],
			limitFlow: 0,
			passedFlow: 0,
			message: 'made-up'
		});
		const text = systemPointNote(point, { project: renamed, solved, units: SI_UNITS }).text;
		expect(text).toContain(`passes New name, which passes no flow that way (${CHECK_RULE}).`);
		expect(text).not.toContain('Old name');
	});
});

describe("the anchor probe's words keep the API's sentence (solver-limits.md §6.3 B-closed)", () => {
	// A guard: a point that no start converges at, where holding the pump's freed side at fixed
	// levels shows a vertical, is valve_at_switch with the probe's clause after the closed cut's
	// words, which none of the readers above tells ('closed, it holds' one-sided, with no state;
	// 'both' at the limit alone; 'both' at a floor equal to the limit ending with the clause). The
	// API's messages (system_curve.py `_anchored_closed_cut`, the skeptics' networks E, J2 and G2b
	// and the review's station_g2b, the failing level's words as the second review of B-closed
	// left them, BC2-A3 and W1), ids renamed to this project's.
	const CLAUSE =
		" (no solve from the network's starts converged here: with the pump's discharge held at a fixed level, as a reservoir would hold it, no flow enters or leaves the network there at a head across the pump of 1.20091 m)";
	const API = {
		limitAlone:
			"the head across the pump is undetermined: at this flow, the flow limit, any head across the pump holds: closed, PSV 'PS' (passing no flow, with it closed by its rule) could hold any head across the pump at or above 1.20091 m and any at or below it (a PSV passes no reverse flow, and no flow while the pressure at its inlet would fall below its setting), and no reservoir or reference node fixes the pressure between it and the pump" +
			CLAUSE,
		floorToo:
			"the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: closed, FCV 'V1' (passing no flow, with it open at zero flow) could hold any head across the pump at or above 1.20091 m, and closed, FCV 'V1' (passing no flow, with it open at zero flow) any at or below it (an FCV passes neither reverse flow nor more than its setpoint), and no reservoir or reference node fixes the pressure between it and the pump" +
			CLAUSE,
		twoSides:
			"the head across the pump is undetermined: at this flow, both the flow limit and its floor, any head across the pump holds: closed, check valve 'CV' (passing no flow, with it open at zero flow) could hold any head across the pump at or above 1.20091 m, and closed, check valve 'SC' (passing no flow, with it open at zero flow) any at or below it (a check valve passes no reverse flow), and no reservoir or reference node fixes the pressure between them and the pump" +
			CLAUSE,
		foot: "the head across the pump is undetermined: at this flow, the flow limit, check valve 'CV' passes no flow (a check valve passes no reverse flow); closed, it holds any head across the pump at or above 7.67599 m, and no reservoir or reference node fixes the pressure between it and the pump (no solve from the network's starts converged here: with the pump's discharge held at a fixed level, as a reservoir would hold it, no flow enters or leaves the network there at a head across the pump of 7.67599 m, and with the pump's discharge held 0.0252932 m lower, within 0.5 % or 0.01 m of that head, an assigned flow cannot be carried)",
		station:
			"the rise across the station is undetermined: at this flow, the flow limit, check valve 'CV' passes no flow (a check valve passes no reverse flow); closed, it holds any rise across the station at or above 7.67599 m, and no reservoir or reference node fixes the pressure between it and the station (no solve from the network's starts converged here: with the station's outlet held at a fixed level, as a reservoir would hold it, no flow enters or leaves the network there at a rise across the station of 7.67599 m, and with the station's outlet held 0.0252932 m lower, within 0.5 % or 0.01 m of that rise, an assigned flow cannot be carried)"
	};
	const point = (
		componentIds: string[],
		message: string,
		openHead: number,
		openHeadBound: 'lower' | 'both'
	) =>
		systemCurvePoint({
			flow: 0.02,
			reason: 'valve_at_switch',
			componentIds,
			openHead,
			openHeadBound,
			message
		});

	it("keeps the API's sentence for each kind of claim, with names and display units", () => {
		for (const [p, context] of [
			[point(['PS'], API.limitAlone, 1.2009147309991448, 'both'), SI],
			[point(['V1'], API.floorToo, 1.2009147309991128, 'both'), SI],
			[point(['CV', 'SC'], API.twoSides, 1.2009147309991128, 'both'), SI],
			[point(['CV'], API.foot, 7.675985739339296, 'lower'), SI],
			[point(['CV'], API.foot, 7.675985739339296, 'lower'), US],
			[point(['CV'], API.station, 7.6759857393394455, 'lower'), { ...SI, subject: 'station' }]
		] as const) {
			expect(systemPointNote(p, context)).toEqual(keptNote(p.message, context));
		}
		// Every quantity in the user's units, as in every other text of the API's.
		const { text } = systemPointNote(point(['CV'], API.foot, 7.675985739339296, 'lower'), US);
		expect(text).toMatch(
			/^The head across the pump is undetermined: at this flow, the flow limit, /
		);
		expect(text).toContain('at or above 25.18 ft');
		expect(text).not.toMatch(/\d m\b/);
	});
});
