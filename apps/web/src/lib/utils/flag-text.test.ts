/**
 * Flag text in the project's names and display units. Flags are made-up test inputs shaped like
 * the API's (codes, details keys and message wording of apps/api solver/results.py); expected
 * conversions are computed here from the unit definitions.
 */
import { describe, expect, it } from 'vitest';
import type { ConvergenceReport, Project } from '../api/types';
import { assignedFlowProject } from '../testing/helpers';
import { flag } from '../testing/results';
import { gravityBranchExample, pumpTransferExample } from './examples';
import {
	convergenceNamedIds,
	flagText,
	messageText,
	namedElements,
	nonFiniteBalanceIds,
	nonFiniteLawIds,
	readableText,
	singularStepIds
} from './flag-text';
import { IMPERIAL_UNITS, SI_UNITS } from './units';

const IN = 0.0254;
const FT = 0.3048;
const PSI = (0.45359237 * 9.80665) / (IN * IN);
const GPM = (231 * IN ** 3) / 60;
const sig4 = (v: number) => String(Number(v.toPrecision(4)));
const ft2 = (m: number) => String(Number((m / FT).toFixed(2)));

const pumpProject = pumpTransferExample();
const us = (project: Project = pumpProject) => ({ project, prefs: IMPERIAL_UNITS });

describe('flag text from code and details', () => {
	it('pump outside its curve: the flow in display units, no ids', () => {
		const text = flagText(
			flag({
				code: 'PUMP_OUTSIDE_CURVE',
				severity: 'warning',
				message:
					"pump 'P1' operates at 0.0475089 m³/s, outside its curve's flow range at speed 1 (0 to 0.04 m³/s)",
				componentId: 'P1',
				details: { flow: 0.0475089, speed: 1, curve: 'head' }
			}),
			us()
		);
		expect(text).toBe(
			`It operates at ${sig4(0.0475089 / GPM)} gpm, outside the flow range of its curve at 100 % speed: the head is extrapolated along the curve's end slope (dashed on the pump chart).`
		);
		expect(text).not.toMatch(/m³\/s|'P1'/);
	});

	it('a pressure below the vapor pressure: absolute, in psia, at the named port', () => {
		const text = flagText(
			flag({
				code: 'BELOW_VAPOR_PRESSURE',
				severity: 'invalid',
				message: "absolute pressure at 'P1:suction' (-52340.5 Pa) is below the vapor pressure",
				componentId: 'P1',
				portId: 'suction',
				details: { absolutePressure: -52340.5, vaporPressure: 2339 }
			}),
			us()
		);
		expect(text).toBe(
			`The absolute pressure at Suction is ${sig4(-52340.5 / PSI)} psia, below the vapor pressure (${sig4(2339 / PSI)} psia): the liquid would flash.`
		);
	});

	it('pipes are numbered from 1, as in the tables', () => {
		const text = flagText(
			flag({
				code: 'TRANSITIONAL_FLOW',
				severity: 'warning',
				message: "connection 'L1' pipe 2: Re = 2909 is in the transition range",
				connectionId: 'L1',
				details: { segmentIndex: 1, reynoldsNumber: 2908.8 }
			}),
			{ project: pumpProject, prefs: SI_UNITS }
		);
		expect(text).toMatch(/^Pipe 2: Re = 2909 is in the laminar–turbulent transition range/);
	});

	it('a pipe outside a correlation range keeps the number the API gives it (from 1)', () => {
		const text = flagText(
			flag({
				code: 'CORRELATION_OUT_OF_RANGE',
				severity: 'warning',
				message: "connection 'L1' pipe 2: made-up reason for the test",
				connectionId: 'L1',
				details: { segmentIndex: 1, reynoldsNumber: 2.5e8 }
			}),
			{ project: pumpProject, prefs: SI_UNITS }
		);
		expect(text).toBe('Pipe 2: Made-up reason for the test');
	});

	it('a fitting is named, numbered from 1, with the reason the API gives', () => {
		const text = flagText(
			flag({
				code: 'CORRELATION_OUT_OF_RANGE',
				severity: 'warning',
				message:
					"connection 'L1' fitting 1 (elbow_90_lr): its K correlation is for turbulent flow (Re = 900)",
				connectionId: 'L1',
				details: { fittingIndex: 0, reynoldsNumber: 900 }
			}),
			{ project: pumpProject, prefs: SI_UNITS, fittingName: () => 'Library elbow name' }
		);
		expect(text).toBe(
			'Library elbow name (fitting 1): Its K correlation is for turbulent flow (Re = 900)'
		);
	});

	it('pump flow reversal: dead-headed or stopped by the system head', () => {
		const reversal = (headRise: number, extra: Record<string, number | string> = {}) =>
			flag({
				code: 'PUMP_FLOW_REVERSAL',
				severity: 'invalid',
				message: 'made-up',
				componentId: 'P1',
				details: { headRise, shutoffHead: 30, ...extra }
			});
		// Dead-headed, the side closed off holds it at zero flow, whatever closed it (a check valve
		// the system head keeps shut, or a PRV its rule closed, where flow would go forward): no
		// reversal and no check are claimed (proposals/solver-limits.md §3 D7).
		const dead = (side: string) =>
			`${side} is closed off, so it runs dead-headed at its shutoff head (${ft2(30)} ft), held at zero flow.`;
		// The side closed off, from details.closedOff (loose ends CS-1).
		expect(flagText(reversal(30, { closedOff: 'suction' }), us())).toBe(dead('Its suction'));
		expect(flagText(reversal(30, { closedOff: 'discharge' }), us())).toBe(dead('Its discharge'));
		// Without closedOff (an API before it), a head rise not above the shutoff head is a dead-head
		// on a side the words do not name. This replaced 'Its discharge is closed off' for that case.
		expect(flagText(reversal(30), us())).toBe(dead('One of its sides'));
		for (const deadHead of [
			reversal(30, { closedOff: 'suction' }),
			reversal(30, { closedOff: 'discharge' }),
			reversal(30)
		]) {
			expect(flagText(deadHead, us())).not.toMatch(/revers|check|exceeds/);
		}
		// Both sides closed off: the API gives the shutoff head alone (the pump has no result).
		const both = flag({
			code: 'PUMP_FLOW_REVERSAL',
			severity: 'invalid',
			message: 'made-up',
			componentId: 'P1',
			details: { shutoffHead: 30, closedOff: 'both' }
		});
		// No head is known on either side, so no system head is set against its shutoff head (D7).
		expect(flagText(both, us())).toBe(
			`Both its sides are closed off, so it is held at zero flow (its shutoff head: ${ft2(30)} ft).`
		);
		expect(flagText(both, us())).not.toMatch(/revers|check|exceeds/);
		// A side this app does not know: the API's message (names for ids).
		expect(flagText(reversal(30, { closedOff: 'sideways' }), us())).toBe('Made-up');
		const above = `The system head across it (${ft2(35)} ft) exceeds its shutoff head (${ft2(30)} ft)`;
		expect(flagText(reversal(35), us())).toBe(
			`${above}: flow would reverse, and the pump's check holds it at zero flow.`
		);
		// A curve whose peak the system head does not exceed (CS-2): no reverse flow said, and no
		// part of the curve named for the running point (it may lie on the rising part).
		const band = flagText(reversal(35, { peakHead: 36, peakFlow: 0.01 }), us());
		expect(band).toBe(
			`${above} but not its curve's peak (${ft2(36)} ft at ${sig4(0.01 / GPM)} gpm): a running point may exist where the curve is above its shutoff head, which the solver's status rule (EPANET 2.2's, against the shutoff head) does not look for, and the pump's check holds it at zero flow.`
		);
		expect(band).not.toMatch(/reverse|falling/);
		expect(flagText(reversal(35, { peakHead: 36 }), us())).toContain(
			`but not its curve's peak (${ft2(36)} ft): a running point`
		);
	});

	it('a control valve setpoint in its own unit, gauge for pressure', () => {
		const project = pumpTransferExample();
		const text = flagText(
			flag({
				code: 'CONTROL_VALVE_SETPOINT_NOT_MET',
				severity: 'info',
				message: "PRV 'V1' is open: it cannot hold its outlet pressure setpoint 150000",
				componentId: 'V1',
				details: { state: 'open', setpoint: 150000 }
			}),
			{ ...us(project), valveTypes: { V1: 'prv' } }
		);
		expect(text).toBe(
			`It is open: it cannot hold its outlet pressure setpoint (${sig4(150000 / PSI)} psig).`
		);
	});

	it('a speed-controlled pump off its setpoint: flows in display units, speeds in %', () => {
		// Details and message as the API writes them (solver/results.py), made-up values.
		const notMet = (state: string, flow: number, message: string, closedOff?: string) =>
			flag({
				code: 'PUMP_SETPOINT_NOT_MET',
				severity: 'info',
				message,
				componentId: 'P1',
				details: {
					state,
					setpoint: 0.012,
					flow,
					speed: 0.9,
					minSpeed: 0.4,
					maxSpeed: 0.9,
					...(closedOff === undefined ? {} : { closedOff })
				}
			});
		const setpoint = `${sig4(0.012 / GPM)} gpm`;
		expect(
			flagText(
				notMet(
					'max_speed',
					0.0098,
					"pump 'P1' runs at its maximum speed 0.9 and delivers 0.0098 m³/s, below its setpoint 0.012 m³/s (flow control)"
				),
				us()
			)
		).toBe(
			`It runs at its maximum speed (90 %) and delivers ${sig4(0.0098 / GPM)} gpm, below its flow setpoint (${setpoint}).`
		);
		expect(flagText(notMet('min_speed', 0.015, 'made-up'), us())).toBe(
			`It runs at its minimum speed (40 %) and passes ${sig4(0.015 / GPM)} gpm, above its flow setpoint (${setpoint}): the system drives more flow through it even at that speed.`
		);
		expect(flagText(notMet('no_flow', 0, 'made-up'), us())).toBe(
			`It has no flow: the head across it exceeds its shutoff head at its maximum speed (90 %), so it delivers none of its flow setpoint (${setpoint}).`
		);
		// A side closed off (details.closedOff): dead-headed at the shutoff head, not above it.
		expect(flagText(notMet('no_flow', 0, 'made-up', 'discharge'), us())).toBe(
			`It has no flow: its discharge is closed off, so it runs dead-headed at its shutoff head at its maximum speed (90 %) and delivers none of its flow setpoint (${setpoint}).`
		);
		expect(flagText(notMet('no_flow', 0, 'made-up', 'suction'), us())).toBe(
			`It has no flow: its suction is closed off, so it runs dead-headed at its shutoff head at its maximum speed (90 %) and delivers none of its flow setpoint (${setpoint}).`
		);
		expect(flagText(notMet('no_flow', 0, 'made-up', 'both'), us())).toBe(
			`It is held at no flow at its maximum speed (90 %) and both its sides are closed off, so it delivers none of its flow setpoint (${setpoint}).`
		);
		for (const text of ['discharge', 'suction', 'both'].map((side) =>
			flagText(notMet('no_flow', 0, 'made-up', side), us())
		)) {
			expect(text).not.toMatch(/exceeds/);
		}
		// Without the details it needs, the API's message in names and display units.
		const bare = flag({
			code: 'PUMP_SETPOINT_NOT_MET',
			severity: 'info',
			message: "pump 'P1' runs at its maximum speed 0.9 and delivers 0.0098 m³/s",
			componentId: 'P1',
			details: { state: 'max_speed' }
		});
		expect(flagText(bare, { project: pumpProject, prefs: SI_UNITS })).toBe(
			'Pump “Transfer pump” runs at its maximum speed 0.9 and delivers 9.8 L/s'
		);
	});

	it('cavitation, check valve, reservoir port and isolated section', () => {
		expect(
			flagText(
				flag({
					code: 'CAVITATION',
					severity: 'invalid',
					message: 'made-up',
					componentId: 'P1',
					details: { npshAvailable: 2, npshRequired: 3, npshMargin: -1 }
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toBe('NPSH available 2 m is below NPSH required 3 m (margin -1 m): the pump would cavitate.');
		expect(
			flagText(
				flag({
					code: 'CHECK_VALVE_CLOSED',
					severity: 'info',
					message: 'made-up',
					componentId: 'V1',
					details: { headDifference: -2.5, crackingHead: 0.1 }
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toBe(
			'Closed: the head across it (-2.5 m) does not exceed its cracking head (0.1 m) in the forward direction.'
		);
		expect(
			flagText(
				flag({
					code: 'PORT_ABOVE_LIQUID_LEVEL',
					severity: 'invalid',
					message: 'made-up',
					componentId: 'R1',
					portId: 'port_1',
					details: { portElevation: 5, liquidSurfaceElevation: 4 }
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toBe('Port 1 is above the liquid surface (5 m > 4 m): it would draw air.');
		expect(
			flagText(
				flag({
					code: 'ISOLATED_SECTION',
					severity: 'info',
					message: 'made-up',
					componentId: 'P1',
					details: { componentIds: 'P1, V1' }
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toMatch(/closed off\): Transfer pump, Discharge isolation valve\./);
	});

	it('a check valve whose cracking head overflows: the API words, without crackingHead', () => {
		// apps/api solver/results.py (proposals/solver-limits.md §5 SB-3): the cracking head is
		// not a finite number, so the details leave it out and the text falls back to the message.
		const overflow = flag({
			code: 'CHECK_VALVE_CLOSED',
			severity: 'info',
			message:
				"check valve 'V1' is closed: its cracking head Δp_c/(ρ g), at a cracking pressure of 1e+06 Pa and the fluid's density of 5e-305 kg/m³, is above the largest floating-point number (1.79769e+308 m), so the head across it (19 m) cannot exceed it in the forward direction",
			componentId: 'V1',
			details: { headDifference: 19 }
		});
		const si = { project: pumpProject, prefs: SI_UNITS };
		const text = flagText(overflow, si);
		expect(text).toBe(messageText(overflow, si));
		// 1e6 Pa in kPa, and the largest double at four figures (RESULT_DIGITS) in metres.
		expect(text).toBe(
			`Check valve “Discharge isolation valve” is closed: its cracking head Δp_c/(ρ g), at a cracking pressure of ${1e6 / 1000} kPa and the fluid's density of 5e-305 kg/m³, is above the largest floating-point number (1.798×10³⁰⁸ m), so the head across it (19 m) cannot exceed it in the forward direction`
		);
		// In feet the largest double overflows, so it stays as the API quotes it, in metres.
		const imperial = flagText(overflow, us());
		expect(imperial).toBe(messageText(overflow, us()));
		expect(imperial).toContain('is above the largest floating-point number (1.79769e+308 m)');
		expect(imperial).toContain(`so the head across it (${sig4(19 / FT)} ft)`);
		for (const shown of [text, imperial]) expect(shown).not.toMatch(/\binf\b|nan|infinity/i);
	});
});

describe('flag text from the message', () => {
	it('replaces ids with names and converts SI quantities by their unit', () => {
		const gravity = gravityBranchExample();
		const text = messageText(
			flag({
				code: 'CORRELATION_OUT_OF_RANGE',
				severity: 'warning',
				message:
					"branch 'T1': the run pipes differ in inner diameter (0.10226 m and 0.07792 m); see 'L1'",
				componentId: 'T1'
			}),
			{ project: gravity, prefs: IMPERIAL_UNITS }
		);
		expect(text).toBe(
			`The run pipes differ in inner diameter (${sig4(0.10226 / IN)} in and ${sig4(0.07792 / IN)} in); see “Elevated tank → Distribution tee”`
		);
	});

	it('keeps what it does not know, and capitalizes', () => {
		expect(
			messageText(
				flag({
					code: 'NOT_CONVERGED',
					severity: 'invalid',
					message: "the solve did not converge: unsupported pattern at 'X9'"
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toBe("The solve did not converge: unsupported pattern at 'X9'");
	});

	it('names a port of a component and converts a pressure without adding a marker', () => {
		expect(
			messageText(
				flag({
					code: 'BELOW_VAPOR_PRESSURE',
					severity: 'invalid',
					message: "absolute pressure at 'P1:suction' (-52340.5 Pa) is below 0 Pa"
				}),
				{ project: pumpProject, prefs: SI_UNITS }
			)
		).toBe('Absolute pressure at “Suction of Transfer pump” (-52.34 kPa) is below 0 kPa');
	});
});

describe('assigned-flow nodes (SDD §4.11)', () => {
	const project = assignedFlowProject(0.012);

	it('a pressure below the vapor pressure at the node: absolute, and why it is not raised', () => {
		// The message as the API writes it (solver/results.py); the values are made up.
		const text = flagText(
			flag({
				code: 'BELOW_VAPOR_PRESSURE',
				severity: 'invalid',
				message:
					"absolute pressure at 'AF1:port_1' (20678.2 Pa) is below the vapor pressure (31200.9 Pa); the liquid would flash",
				componentId: 'AF1',
				portId: 'port_1',
				details: { absolutePressure: 20678.15, vaporPressure: 31200.93 }
			}),
			us(project)
		);
		expect(text).toBe(
			`The absolute pressure at the node is ${sig4(20678.15 / PSI)} psia, below the vapor pressure (${sig4(31200.93 / PSI)} psia): the liquid would flash. The assigned flow is fixed whatever the pressure, and carrying it takes this pressure.`
		);
	});

	it('a node that no reservoir reaches: names, display units and the components named', () => {
		// The convergence message as the API writes it (solver/gga.py, status.py); made-up ids.
		const closed = {
			...project,
			components: [
				...project.components,
				{
					id: 'V1',
					name: 'Isolation valve',
					elevation: 0,
					type: 'valve' as const,
					valveType: 'gate' as const,
					status: 'isolated' as const,
					ports: [
						{ id: 'inlet', nominalSize: 0.1016, direction: 'inlet' as const },
						{ id: 'outlet', nominalSize: 0.1016, direction: 'outlet' as const }
					]
				}
			]
		};
		const message =
			"no reservoir or reference node reaches assigned-flow node 'AF1' (takes 0.012 m³/s out " +
			'of the network) through open elements, so no steady state carries that flow (an ' +
			'assigned-flow node fixes a flow, not a pressure; EPANET reports such a part as ' +
			"disconnected); closed around it: valve 'V1' (isolated)";
		expect(readableText(message, closed, IMPERIAL_UNITS)).toBe(
			`No reservoir or reference node reaches assigned-flow node “Process user” (takes ${sig4(0.012 / GPM)} gpm out ` +
				'of the network) through open elements, so no steady state carries that flow (an ' +
				'assigned-flow node fixes a flow, not a pressure; EPANET reports such a part as ' +
				'disconnected); closed around it: valve “Isolation valve” (isolated)'
		);
		expect(namedElements(message, closed)).toEqual([
			{ kind: 'component', id: 'AF1' },
			{ kind: 'component', id: 'V1' }
		]);
		// A port's key names its component; ids the project does not have are left out.
		expect(namedElements("at 'AF1:port_1' and 'X9', then 'AF1'", closed)).toEqual([
			{ kind: 'component', id: 'AF1' }
		]);
	});
});

describe('a solve that diverged (NOT_CONVERGED, CLAUDE.md D7)', () => {
	// The API's messages and details (solver/gga.py diverged_message, solver/results.py), as the
	// real solver printed them for two pipes at a runaway flow and for two equipment items
	// (apps/api tests/unit/test_nonfinite_laws.py), with ids of this project's elements.
	const pipes =
		"the iteration diverged (non-finite head loss): not a finite number in the laws of 'L1' " +
		"(head loss at a flow of 4.09e+300 m³/s) and 'L2' (head loss at a flow of 4.09e+300 m³/s)";
	const items =
		"the iteration diverged (non-finite head loss): not a finite number in the laws of 'P1' " +
		"(head loss at a flow of 23.9 m³/s; loss coefficient c = 3.2e+305 s²/m⁵) and 'V1' (head " +
		'loss at a flow of 23.9 m³/s; loss coefficient K/(2 g A²) = 1.69351e+308 s²/m⁵)';
	const diverged = (message: string, nonFiniteLawAt: string) =>
		flag({
			code: 'NOT_CONVERGED',
			severity: 'invalid',
			message: `the solve did not converge: ${message}`,
			details: { maxEnergyResidualAt: nonFiniteLawAt.split(', ')[0]!, nonFiniteLawAt }
		});

	it('names a pipe connection by its piping and a component by its name, flows in display units', () => {
		expect(flagText(diverged(pipes, 'L1, L2'), us())).toBe(
			'The solve did not converge: the iteration diverged (non-finite head loss): not a finite ' +
				'number in the laws of “Suction tank → Transfer pump” (head loss at a flow of 6.483×10³⁰⁴ ' +
				'gpm) and “Transfer pump → Discharge isolation valve” (head loss at a flow of 6.483×10³⁰⁴ gpm)'
		);
		expect(Number((4.09e300 / GPM).toPrecision(4))).toBe(6.483e304);
		// A loss coefficient c (s²/m⁵) has no display unit: it is shown as the API states it.
		expect(readableText(items, pumpProject, IMPERIAL_UNITS)).toBe(
			'The iteration diverged (non-finite head loss): not a finite number in the laws of ' +
				`“Transfer pump” (head loss at a flow of ${sig4(23.9 / GPM)} gpm; loss coefficient c = ` +
				`3.2e+305 s²/m⁵) and “Discharge isolation valve” (head loss at a flow of ${sig4(23.9 / GPM)} ` +
				'gpm; loss coefficient K/(2 g A²) = 1.69351e+308 s²/m⁵)'
		);
	});

	it("names every connection after a fittings' coefficient, whose apostrophe pairs with no id", () => {
		// The real solver's message for two pipes at a runaway flow with an elbow on each, and on
		// the first only (gga.law_coefficient: "fittings' loss coefficient"), with this project's ids.
		const fittings = "fittings' loss coefficient Σ n K/(2 g A²) = 189.299 s²/m⁵";
		const both =
			"the iteration diverged (non-finite head loss): not a finite number in the laws of 'L1' " +
			`(head loss at a flow of 4.09e+300 m³/s; ${fittings}) and 'L2' (head loss at a flow of ` +
			`4.09e+300 m³/s; ${fittings})`;
		const first =
			"the iteration diverged (non-finite head loss): not a finite number in the laws of 'L1' " +
			`(head loss at a flow of 4.09e+300 m³/s; ${fittings}) and 'L2' (head loss at a flow of ` +
			'4.09e+300 m³/s)';
		const flow = '6.483×10³⁰⁴ gpm';
		expect(flagText(diverged(both, 'L1, L2'), us())).toBe(
			'The solve did not converge: the iteration diverged (non-finite head loss): not a finite ' +
				`number in the laws of “Suction tank → Transfer pump” (head loss at a flow of ${flow}; ` +
				`${fittings}) and “Transfer pump → Discharge isolation valve” (head loss at a flow of ` +
				`${flow}; ${fittings})`
		);
		expect(readableText(first, pumpProject, IMPERIAL_UNITS)).toBe(
			'The iteration diverged (non-finite head loss): not a finite number in the laws of ' +
				`“Suction tank → Transfer pump” (head loss at a flow of ${flow}; ${fittings}) and ` +
				`“Transfer pump → Discharge isolation valve” (head loss at a flow of ${flow})`
		);
		for (const message of [both, first]) {
			expect(namedElements(message, pumpProject)).toEqual([
				{ kind: 'connection', id: 'L1' },
				{ kind: 'connection', id: 'L2' }
			]);
		}
		// A port's key is still read as a quoted id.
		expect(readableText("at 'P1:suction' and 'L1'", pumpProject, SI_UNITS)).toBe(
			'At “Suction of Transfer pump” and “Suction tank → Transfer pump”'
		);
	});

	it('lists the components and pipe connections the message names, as elements to link', () => {
		expect(namedElements(pipes, pumpProject)).toEqual([
			{ kind: 'connection', id: 'L1' },
			{ kind: 'connection', id: 'L2' }
		]);
		expect(namedElements(items, pumpProject)).toEqual([
			{ kind: 'component', id: 'P1' },
			{ kind: 'component', id: 'V1' }
		]);
		// Each once, in the order named; a connection the project does not have is left out.
		expect(namedElements("'L3' and 'P1:suction', then 'L9', 'L3' and 'P1'", pumpProject)).toEqual([
			{ kind: 'connection', id: 'L3' },
			{ kind: 'component', id: 'P1' }
		]);
	});

	it("names, for a convergence report, the ids its message quotes, then the report's list, each once", () => {
		// What the convergence card links and the export's About sheet lists (proposals/solver-limits.md
		// §3 D1): the report's oscillatingComponents are what the message names as the cause, in
		// lists it does not always quote; the message can quote more (made-up test inputs shaped like
		// the API's messages, with this project's ids).
		const report = (message: string, oscillatingComponents: string[]): ConvergenceReport => ({
			innerIterations: 40,
			outerIterations: 3,
			maxContinuityResidual: { value: 0, elementId: 'P1:suction' },
			maxEnergyResidual: { value: 0, elementId: 'L1' },
			oscillatingComponents,
			message
		});
		// An empty list beside a message that quotes components (a part no reservoir reaches,
		// closed by a valve): those components.
		const closedOff =
			"no reservoir or reference node reaches 'P1' through open elements, so no steady state " +
			"carries that flow; closed around it: valve 'V1' (isolated)";
		expect(convergenceNamedIds(report(closedOff, []), pumpProject)).toEqual(['P1', 'V1']);
		// A list the message names without quotes: the list.
		const cycle = 'statuses oscillate between states already solved (components: P1, V1)';
		expect(convergenceNamedIds(report(cycle, ['V1', 'P1']), pumpProject)).toEqual(['V1', 'P1']);
		// Both, overlapping: the quoted ids first (a port's key names its component, a pipe
		// connection is named too, an id the project does not have is left out of the quoted
		// ones), then the list's others; each once.
		const both =
			"over-controlled: valve 'V1' and 'P1:discharge' hold 'L3' and 'X9' (control valves: V1, R2)";
		expect(convergenceNamedIds(report(both, ['V1', 'R2']), pumpProject)).toEqual([
			'V1',
			'P1',
			'L3',
			'R2'
		]);
		expect(convergenceNamedIds(report('converged in 12 iterations', []), pumpProject)).toEqual([]);
	});

	it("takes the energy balances and the lost weights from their own details, never the law's", () => {
		// The API's lists (apps/api solver/results.py: gga.NonFiniteBalance, gga.LostWeight).
		const notConverged = (details: Record<string, string | number>) =>
			flag({ code: 'NOT_CONVERGED', severity: 'invalid', message: 'x', details });
		const balance = notConverged({ maxEnergyResidualAt: 'L1', nonFiniteBalanceAt: 'L1' });
		expect(nonFiniteBalanceIds(balance)).toEqual(['L1']);
		expect(nonFiniteLawIds(balance)).toEqual([]);
		expect(singularStepIds(balance)).toEqual([]);
		const lost = notConverged({ singularStepAt: 'VA, VB, VA', singularStepSlope: 8.46e17 });
		expect(singularStepIds(lost)).toEqual(['VA', 'VB']);
		expect(nonFiniteLawIds(lost)).toEqual([]);
		expect(nonFiniteBalanceIds(lost)).toEqual([]);
		// Another flag, or details not in the form expected: none.
		expect(nonFiniteBalanceIds(undefined)).toEqual([]);
		expect(singularStepIds(notConverged({ singularStepAt: 3 }))).toEqual([]);
		expect(
			singularStepIds(
				flag({
					code: 'ISOLATED_SECTION',
					severity: 'warning',
					message: 'x',
					details: { singularStepAt: 'V1' }
				})
			)
		).toEqual([]);
	});

	it("takes the laws that were not finite from the flag's details, in link order", () => {
		expect(nonFiniteLawIds(diverged(pipes, 'L1, L2'))).toEqual(['L1', 'L2']);
		expect(nonFiniteLawIds(diverged(items, 'P1, V1, P1'))).toEqual(['P1', 'V1']);
		// Another flag, a solve that did not diverge, or details not in the form expected: none.
		expect(nonFiniteLawIds(undefined)).toEqual([]);
		expect(
			nonFiniteLawIds(flag({ code: 'NOT_CONVERGED', severity: 'invalid', message: 'x' }))
		).toEqual([]);
		expect(
			nonFiniteLawIds(
				flag({
					code: 'NOT_CONVERGED',
					severity: 'invalid',
					message: 'x',
					details: { nonFiniteLawAt: 3 }
				})
			)
		).toEqual([]);
		expect(
			nonFiniteLawIds(
				flag({
					code: 'ISOLATED_SECTION',
					severity: 'warning',
					message: 'x',
					details: { nonFiniteLawAt: 'L1' }
				})
			)
		).toEqual([]);
	});
});

describe("text from the API in the project's units and names", () => {
	/** Heads in feet, lengths in metres and diameters in millimetres: three units for one "m". */
	const mixed = { ...SI_UNITS, head: 'ft' as const };
	const read = (text: string, project: Project = pumpProject) => readableText(text, project, mixed);

	it('shows a head in the head unit, a length in the length unit, a diameter in its own', () => {
		expect(read('the system head across it (30.48 m) exceeds its shutoff head (15.24 m)')).toBe(
			'The system head across it (100 ft) exceeds its shutoff head (50 ft)'
		);
		// The worded forms of the convergence report, a system curve's point and a duty check.
		expect(
			read('its energy residual fell from 0.6096 m to 0.3048 m, each time to 0.5 of the last')
		).toBe('Its energy residual fell from 2 ft to 1 ft, each time to 0.5 of the last');
		expect(read("open at its switch, against the solve's 3.048 m")).toBe(
			"Open at its switch, against the solve's 10 ft"
		);
		expect(read('the port at 12 m is above the liquid surface (12 m > 10 m)')).toBe(
			'The port at 39.37 ft is above the liquid surface (12 m > 10 m)'
		);
		expect(
			read('an inner diameter of 0.1 m and a length of 30 m give a head loss of 3.048 m')
		).toBe('An inner diameter of 100 mm and a length of 30 m give a head loss of 10 ft');
		expect(read('US Standard Atmosphere 1976 at the site elevation 250 m')).toBe(
			'US Standard Atmosphere 1976 at the site elevation 250 m'
		);
	});

	it('converts both ends of a range that quotes its unit once', () => {
		// The API's own words: solver/fittings.py, branches.py, builder.py and pump_groups.py.
		const table =
			'diameter 0.7366 m is outside the sizes the Crane table covers (0.0508 to 0.6096 m; ';
		expect(readableText(table, pumpProject, SI_UNITS)).toBe(
			'Diameter 736.6 mm is outside the sizes the Crane table covers (50.8 to 609.6 mm; '
		);
		expect(readableText(table, pumpProject, IMPERIAL_UNITS)).toBe(
			'Diameter 29 in is outside the sizes the Crane table covers (2 to 24 in; '
		);
		expect(read('Points: 9 rises from 3.048 to 30.48 m, evenly spaced')).toBe(
			'Points: 9 rises from 10 to 100 ft, evenly spaced'
		);
		expect(read('flows x from 0.01 to 0.02 m³/s')).toBe('Flows x from 10 to 20 L/s');
	});

	it("shows a table's end and a pipe's bore as diameters", () => {
		expect(
			read(
				"'run' pipe inner diameter 1.2 m is outside the schedule-40 sizes (0.00684 to 0.8759 m, NPS 1/8 to 36); K evaluated at the table's end, 0.8759 m, whose loss is 3.048 m"
			)
		).toBe(
			"'run' pipe inner diameter 1200 mm is outside the schedule-40 sizes (6.84 to 875.9 mm, NPS 1/8 to 36); K evaluated at the table's end, 875.9 mm, whose loss is 10 ft"
		);
		expect(read("its default Crane K at the inlet pipe's 0.034687 m: diameter 0.034687 m is")).toBe(
			"Its default Crane K at the inlet pipe's 34.69 mm: diameter 34.69 mm is"
		);
	});

	it('leaves a power of a metre it has no unit for as quoted', () => {
		expect(read('C² = 0.0025 m⁴')).toBe('C² = 0.0025 m⁴');
	});

	it("leaves a name's own numbers as the user typed them", () => {
		const project = structuredClone(pumpProject);
		const pump = project.components.find((c) => c.type === 'pump');
		if (!pump) throw new Error('the example has a pump');
		pump.name = 'Riser 3 m, 0.02 m³/s, bore 5 Pa';
		expect(readableText(`pump '${pump.id}' loses 3.048 m`, project, IMPERIAL_UNITS)).toBe(
			'Pump “Riser 3 m, 0.02 m³/s, bore 5 Pa” loses 10 ft'
		);
	});
});
