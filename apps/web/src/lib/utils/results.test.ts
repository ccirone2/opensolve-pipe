/**
 * Results tables: element names, flags per row, and display units. Expected values are computed
 * here from the unit definitions (NIST SP 811), not taken from units.ts. The solved states are
 * made-up test inputs (testing/results.ts).
 */
import { describe, expect, it, vi } from 'vitest';
import type {
	BoundaryResult,
	BranchResult,
	Flag,
	Project,
	PumpResult,
	SolvedState,
	UnitPreferences
} from '../api/types';
import type { Workspace } from '../state/workspace.svelte';
import { assignedFlowProject } from '../testing/helpers';
import {
	assignedFlowSolved,
	flag,
	link,
	node,
	pumpResult,
	pumpTransferSolved
} from '../testing/results';
import { testWorkspace } from '../testing/workspace';
import {
	addPort,
	connectPorts,
	deleteComponent,
	disconnect,
	insertComponentInConnection,
	reversePiping,
	updateConnection
} from './edit';
import { createComponent } from './factory';
import { addPipe, removePipe } from './piping';
import { gravityBranchExample, pumpTransferExample } from './examples';
import {
	assignedFlowTable,
	availableViews,
	boundaryTable,
	anyBranchFallback,
	branchBases,
	branchFallback,
	branchTable,
	branchVelocityBasis,
	cellLines,
	compareVersions,
	connectionName,
	elementName,
	elementSummary,
	equipmentTable,
	displayedNumber,
	highestPressureNode,
	NAME_SORT_KEY,
	noteParts,
	smallestNpshMarginRatio,
	sortableColumn,
	sortRows,
	sortValue,
	type Cell,
	type Row,
	type Table,
	type TableSort,
	type ElementRef,
	fastestLink,
	fittingFlags,
	fittingTable,
	flagElement,
	flagsForElement,
	formatResultNumber,
	Formatter,
	groupFlags,
	linkReading,
	linkTable,
	lowestPressureNode,
	outOfDateProject,
	readsAsSolved,
	nodeTable,
	orificeTable,
	pumpControlText,
	PUMP_STATUS_TONES,
	pumpStatusLabel,
	pumpStatusParts,
	pumpTable,
	reliefTable,
	rowsForElement,
	segmentFlags,
	segmentTable,
	setpointText,
	siText,
	valveTable,
	versionsBetween
} from './results';
import { CATEGORY_UNITS, IMPERIAL_UNITS, SI_UNITS } from './units';
import { FIXTURE_NAMES, fixtureInput } from './export/export-testing.testing';
import groupFixture from './__fixtures__/pump-groups-input.json';
import windowPrints from './__fixtures__/window-prints.json';
import { compareWritten, shownQuantities } from '../testing/shown-numbers';

// Definitions (exact): 1 in = 0.0254 m, 1 ft = 0.3048 m, 1 lb = 0.45359237 kg, g_n = 9.80665,
// US gallon = 231 in³.
const IN = 0.0254;
const FT = 0.3048;
const PSI = (0.45359237 * 9.80665) / (IN * IN); // Pa
const GPM = (231 * IN ** 3) / 60; // m³/s
const sig4 = (v: number) => String(Number(v.toPrecision(4)));

const project = pumpTransferExample();

describe('flags', () => {
	const flags = [
		flag({ code: 'TRANSITIONAL_FLOW', severity: 'info', message: 'i1', connectionId: 'L2' }),
		flag({
			code: 'CAVITATION',
			severity: 'invalid',
			message: 'x1',
			componentId: 'P1',
			portId: 'suction'
		}),
		flag({ code: 'PUMP_OUTSIDE_CURVE', severity: 'warning', message: 'w1', componentId: 'P1' }),
		flag({ code: 'NOT_CONVERGED', severity: 'invalid', message: 'x2' })
	];

	it('groups by severity, invalid first, keeping the order within a group', () => {
		expect(groupFlags(flags).map((g) => [g.severity, g.flags.map((f) => f.message)])).toEqual([
			['invalid', ['x1', 'x2']],
			['warning', ['w1']],
			['info', ['i1']]
		]);
		expect(groupFlags(flags.filter((f) => f.severity === 'info')).map((g) => g.severity)).toEqual([
			'info'
		]);
		expect(groupFlags([])).toEqual([]);
	});

	it('finds the element a flag is about', () => {
		expect(flags.map(flagElement)).toEqual([
			{ kind: 'connection', id: 'L2' },
			{ kind: 'component', id: 'P1' },
			{ kind: 'component', id: 'P1' },
			null
		]);
		expect(flagsForElement(flags, { kind: 'component', id: 'P1' }).map((f) => f.message)).toEqual([
			'x1',
			'w1'
		]);
		expect(flagsForElement(flags, { kind: 'connection', id: 'L2' }).map((f) => f.message)).toEqual([
			'i1'
		]);
	});
});

describe('names', () => {
	it('names components and connections, falling back to ids', () => {
		expect(elementName(project, { kind: 'component', id: 'P1' })).toBe('Transfer pump');
		expect(elementName(project, { kind: 'component', id: 'GONE' })).toBe('GONE');
		expect(connectionName(project, 'L1')).toBe('Suction tank → Transfer pump');
		expect(elementName(project, { kind: 'connection', id: 'L9' })).toBe('L9');
	});
});

describe('node table', () => {
	const solved = pumpTransferSolved({
		flags: [
			flag({
				code: 'CAVITATION',
				severity: 'invalid',
				message: 'cav',
				componentId: 'P1',
				portId: 'suction'
			}),
			flag({ code: 'PUMP_OUTSIDE_CURVE', severity: 'warning', message: 'curve', componentId: 'P1' })
		]
	});

	it('lists ports in project order, with names and port labels', () => {
		const table = nodeTable(project, solved, SI_UNITS);
		expect(table.rows.map((r) => [r.name, r.detail])).toEqual([
			['Suction tank', 'Port 1'],
			['Transfer pump', 'Suction'],
			['Transfer pump', 'Discharge'],
			['Discharge isolation valve', 'Inlet'],
			['Discharge isolation valve', 'Outlet'],
			['Discharge tank', 'Port 1']
		]);
	});

	it('marks gauge and absolute pressure in the unit labels (SI and US units)', () => {
		const si = nodeTable(project, solved, SI_UNITS).columns;
		expect(si.find((c) => c.key === 'pressure')?.unit).toBe('kPa(g)');
		expect(si.find((c) => c.key === 'absolutePressure')?.unit).toBe('kPa(a)');
		// PRD §3.2.1: static, dynamic and total pressure per node; the API's `pressure` is the static
		// pressure, so its column is named so.
		expect(si.map((c) => c.label)).toEqual([
			'Elevation',
			'Static pressure',
			'Dynamic pressure',
			'Total pressure',
			'Absolute pressure',
			'Velocity',
			'HGL',
			'EGL'
		]);
		expect(si.find((c) => c.key === 'dynamicPressure')?.unit).toBe('kPa');
		expect(si.find((c) => c.key === 'totalPressure')?.unit).toBe('kPa(g)');
		const us = nodeTable(project, solved, IMPERIAL_UNITS).columns;
		expect(us.find((c) => c.key === 'dynamicPressure')?.unit).toBe('psi');
		expect(us.find((c) => c.key === 'totalPressure')?.unit).toBe('psig');
		expect(us.find((c) => c.key === 'pressure')?.unit).toBe('psig');
		expect(us.find((c) => c.key === 'absolutePressure')?.unit).toBe('psia');
		expect(us.find((c) => c.key === 'hgl')?.unit).toBe('ft');
	});

	it('hides dynamic pressure by default, every other column shown (the owner, 2026-12-06)', () => {
		const columns = nodeTable(project, solved, SI_UNITS).columns;
		expect(columns.filter((c) => c.hiddenByDefault).map((c) => c.key)).toEqual(['dynamicPressure']);
	});

	it('converts SI values to the display units', () => {
		const discharge = nodeTable(project, solved, IMPERIAL_UNITS).rows[2]!;
		expect(discharge.cells.pressure).toBe(sig4(100000 / PSI));
		expect(discharge.cells.absolutePressure).toBe(sig4(201325 / PSI));
		expect(discharge.cells.velocity).toBe(sig4(4 / FT));
		expect(discharge.cells.egl).toBe(sig4(10.8 / FT));
		const kpa = nodeTable(project, solved, SI_UNITS).rows[2]!;
		expect(kpa.cells.pressure).toBe('100');
		const moving = nodeTable(
			project,
			{
				...solved,
				nodeResults: {
					'P1:discharge': {
						...solved.nodeResults['P1:discharge']!,
						dynamicPressure: 7987.2,
						totalPressure: 107987.2
					}
				}
			},
			IMPERIAL_UNITS
		).rows[0]!;
		expect(moving.cells.dynamicPressure).toBe(sig4(7987.2 / PSI));
		expect(moving.cells.totalPressure).toBe(sig4(107987.2 / PSI));
	});

	it('shows a flag on the row of the port it names only', () => {
		const rows = nodeTable(project, solved, SI_UNITS).rows;
		expect(rows.map((r) => r.flags.map((f) => f.message))).toEqual([[], ['cav'], [], [], [], []]);
	});
});

describe('link table', () => {
	const solved = pumpTransferSolved();

	it('names connections from → to and converts flow to gpm', () => {
		const table = linkTable(project, solved, IMPERIAL_UNITS);
		expect(table.columns.find((c) => c.key === 'flow')?.unit).toBe('gpm');
		expect(table.rows.map((r) => r.name)).toEqual([
			'Suction tank → Transfer pump',
			'Transfer pump → Discharge isolation valve',
			'Discharge isolation valve → Discharge tank'
		]);
		expect(table.rows[0]!.cells.flow).toBe(sig4(0.02 / GPM));
		expect(table.rows[0]!.cells.reynoldsNumber).toBe('200000');
		expect(table.rows[0]!.cells.flowRegime).toBe('Turbulent');
	});

	it('lists segments and fittings with K and its source', () => {
		const link = solved.linkResults.L1!;
		const segments = segmentTable('L1', link, IMPERIAL_UNITS);
		expect(segments.columns.find((c) => c.key === 'innerDiameter')?.unit).toBe('in');
		expect(segments.rows[0]!.cells.innerDiameter).toBe(sig4(0.1 / IN));
		const fittings = fittingTable('L1', link, SI_UNITS);
		expect(fittings.rows[0]!.name).toBe('Entrance, sharp-edged');
		expect(fittings.rows[0]!.cells.k).toBe('0.5');
		expect(fittings.rows[0]!.cells.source).toBe('Made-up source for tests (entrance K).');
		const named = fittingTable('L1', link, SI_UNITS, () => 'Library name');
		expect(named.rows[0]!.name).toBe('Library name');
	});

	it('keeps results of connections that no longer exist, by id', () => {
		const edited = { ...project, connections: project.connections.filter((c) => c.id !== 'L2') };
		expect(linkTable(edited, solved, SI_UNITS).rows.map((r) => r.name)).toEqual([
			'Suction tank → Transfer pump',
			'Discharge isolation valve → Discharge tank',
			'L2'
		]);
	});
});

describe('link names from the project the results belong to (proposal export.md decision 8)', () => {
	// The Links view builds its table as here: linkTable(ws.labelsProject, solved, units). The made-up
	// solve signs L3's flow from V1 (Discharge isolation valve) to R2 (Discharge tank), its ends as sent.
	const SOLVED_L3 = 'Discharge isolation valve → Discharge tank';
	const REVERSED_L3 = 'Discharge tank → Discharge isolation valve';

	function solvedWorkspace(): Workspace {
		return testWorkspace(pumpTransferExample(), {
			solver: {
				solve: async () => ({
					success: true,
					computeTime: 0,
					solvedState: pumpTransferSolved(),
					scenario: null
				})
			}
		});
	}

	const row = (ws: Workspace, id: string, solved = ws.store.solved!) =>
		linkTable(ws.labelsProject, solved, SI_UNITS).rows.find((r) => r.key === id)!;

	function reverseL3(ws: Workspace): void {
		const result = ws.store.update((p) => {
			const c = p.connections.find((x) => x.id === 'L3')!;
			[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
			[c.fromPortId, c.toPortId] = [c.toPortId, c.fromPortId];
			c.piping = reversePiping(c.piping);
		}, 'Reverse L3');
		expect(result.ok).toBe(true);
	}

	function rename(ws: Workspace, id: string, name: string): void {
		const result = ws.store.update((p) => {
			p.components.find((c) => c.id === id)!.name = name;
		}, 'Rename');
		expect(result.ok).toBe(true);
	}

	it('names a connection reversed since the solve by its ends as solved, as its flow is signed', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		expect(row(ws, 'L3').name).toBe(SOLVED_L3);
		reverseL3(ws);
		// The project now runs L3 the other way, and the results are out of date.
		expect(connectionName(ws.labelsProject, 'L3')).toBe(REVERSED_L3);
		expect(ws.store.results.stale).toBe(true);
		expect(row(ws, 'L3').name).toBe(SOLVED_L3);
		expect(row(ws, 'L3').cells.flow).toBe('20'); // 0.02 m³/s in L/s, V1 → R2 as solved
		// Undone, the results are current again; solved again reversed, the new solve names it so.
		ws.store.undo();
		expect(ws.store.results.stale).toBe(false);
		expect(row(ws, 'L3').name).toBe(SOLVED_L3);
		const before = ws.store.solved!;
		ws.store.redo();
		await ws.store.solve();
		expect(ws.store.results.stale).toBe(false);
		expect(row(ws, 'L3').name).toBe(REVERSED_L3);
		// The earlier solve, no longer the case's, still names the ends it was solved with.
		expect(row(ws, 'L3', before).name).toBe(SOLVED_L3);
		ws.store.dispose();
	});

	it('names current results from the current project, out-of-date ones from the project as sent', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		// A name is not hydraulic: the results stay current and show it.
		rename(ws, 'V1', 'Gate valve');
		expect(ws.store.results.stale).toBe(false);
		expect(row(ws, 'L2').name).toBe('Transfer pump → Gate valve');
		// Out of date, the rows are named as solved: an id may since name another element.
		reverseL3(ws);
		expect(ws.store.results.stale).toBe(true);
		expect(row(ws, 'L2').name).toBe('Transfer pump → Discharge isolation valve');
		expect(row(ws, 'L3').name).toBe(SOLVED_L3);
		ws.store.dispose();
	});

	it('names a connection merged away since the solve by its ends as solved', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		// Removing V1 joins L2 and L3 into L2, from the pump to the discharge tank.
		const result = ws.store.update(
			(p) => deleteComponent(p, 'V1', { join: true }),
			'Remove and join'
		);
		expect(result.ok).toBe(true);
		expect(connectionName(ws.labelsProject, 'L2')).toBe('Transfer pump → Discharge tank');
		expect(row(ws, 'L2').name).toBe('Transfer pump → Discharge isolation valve');
		expect(row(ws, 'L3').name).toBe(SOLVED_L3);
		ws.store.dispose();
	});

	it('names a solve the store did not keep from the project given', () => {
		const solved = pumpTransferSolved();
		const reversed = structuredClone(project);
		const c = reversed.connections.find((x) => x.id === 'L3')!;
		[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
		expect(linkTable(reversed, solved, SI_UNITS).rows[2]!.name).toBe(REVERSED_L3);
	});
});

describe('linkReading: a solve of a connection read on it as it is now (pipes by identity)', () => {
	/** L2 of two pipes (3 m, then 2 m) with an elbow on the first; the solve has both pipes. */
	function solvedWorkspace(): Workspace {
		const twoPipes = pumpTransferExample();
		const l2 = twoPipes.connections.find((c) => c.id === 'L2')!;
		const a = l2.piping.pipes[0]!;
		l2.piping = {
			pipes: [a, { ...a, length: 2 }],
			fittings: [{ type: 'elbow_90_lr', quantity: 1, pipeIndex: 0 }]
		};
		const one = link().segments[0]!;
		const solvedState = pumpTransferSolved({
			linkResults: {
				...pumpTransferSolved().linkResults,
				L2: link({ segments: [one, { ...one, index: 1 }] })
			}
		});
		return testWorkspace(twoPipes, {
			solver: {
				solve: async () => ({ success: true, computeTime: 0, solvedState, scenario: null })
			}
		});
	}
	const read = (ws: Workspace, id = 'L2') => {
		const solved = ws.store.solved!;
		return linkReading(ws.store.project, outOfDateProject(solved), solved, id);
	};
	/** Each pipe as [connection, index, sign] of the solve, or null. */
	const pipes = (ws: Workspace, id = 'L2') =>
		read(ws, id)!.pipes.map((p) => (p ? [p.connectionId, p.index, p.sign] : null));
	const edit = (ws: Workspace, change: (p: Project) => Project | void) =>
		expect(ws.store.update(change, 'edit').ok).toBe(true);

	it('reads as solved while current, and after edits of values only', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		expect(read(ws)).toEqual({
			flow: 1,
			ends: 1,
			changed: null,
			pipes: [
				{ connectionId: 'L2', index: 0, sign: 1 },
				{ connectionId: 'L2', index: 1, sign: 1 }
			],
			samePipes: true,
			fittings: true
		});
		// The store copies the project for every edit; the pipes stay the pipes solved.
		edit(ws, (p) => {
			p.connections.find((c) => c.id === 'L2')!.piping.pipes[1]!.length = 9;
		});
		expect(ws.store.results.stale).toBe(true);
		expect(readsAsSolved(read(ws)!)).toBe(true);
		ws.store.dispose();
	});

	it('gives the other sign after a reversal, each pipe found where it went', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) => {
			const c = p.connections.find((x) => x.id === 'L2')!;
			[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
			[c.fromPortId, c.toPortId] = [c.toPortId, c.fromPortId];
			c.piping = reversePiping(c.piping);
		});
		expect(read(ws)).toMatchObject({ flow: -1, ends: -1, samePipes: true, fittings: true });
		expect(pipes(ws)).toEqual([
			['L2', 1, -1],
			['L2', 0, -1]
		]);
		ws.store.dispose();
	});

	it('after an insertion, gives the flow by its pipes and no head loss (an end moved)', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) => insertComponentInConnection(p, 'L2', createComponent('gate', p)));
		expect(read(ws)).toMatchObject({
			flow: 1,
			ends: null,
			changed: 'ends',
			samePipes: true,
			fittings: false
		});
		expect(pipes(ws)).toEqual([
			['L2', 0, 1],
			['L2', 1, 1]
		]);
		ws.store.dispose();
	});

	it('after a join, gives each pipe its own connection’s value and no flow', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) => deleteComponent(p, 'V1', { join: true }));
		expect(read(ws)).toMatchObject({
			flow: null,
			ends: null,
			changed: 'ends',
			samePipes: false,
			fittings: false
		});
		expect(pipes(ws)).toEqual([
			['L2', 0, 1],
			['L2', 1, 1],
			['L3', 0, 1]
		]);
		ws.store.dispose();
	});

	it('never by position: pipes added and removed keep their own', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) =>
			updateConnection(p, 'L2', (c) => ({ ...c, piping: removePipe(addPipe(c.piping), 0) }))
		);
		expect(read(ws)).toMatchObject({ flow: 1, ends: 1, samePipes: false, fittings: false });
		expect(pipes(ws)).toEqual([['L2', 1, 1], null]);
		ws.store.dispose();
	});

	it('gives nothing of a new connection that took a solved id, with other ends', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) => disconnect(p, 'L3'));
		edit(ws, (p) => addPort(p, 'R1'));
		edit(ws, (p) =>
			connectPorts(
				p,
				{ componentId: 'V1', portId: 'outlet' },
				{ componentId: 'R1', portId: 'port_2' }
			)
		);
		expect(ws.store.project.connections.find((c) => c.id === 'L3')?.toPortId).toBe('port_2');
		expect(read(ws, 'L3')).toEqual({
			flow: null,
			ends: null,
			changed: 'ends',
			pipes: [null],
			samePipes: false,
			fittings: false
		});
		ws.store.dispose();
	});

	it('gives no flow or head loss to a connection that took a solved id and its ends, but not its pipes', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		// Delete the valve joining its connections, then insert a gate in L2: the gate takes the id
		// V1, and the connection after it the id L3, with the ends L3 was solved with.
		edit(ws, (p) => deleteComponent(p, 'V1', { join: true }));
		edit(ws, (p) => insertComponentInConnection(p, 'L2', createComponent('gate', p)));
		const l3 = ws.store.project.connections.find((c) => c.id === 'L3')!;
		expect([l3.fromComponentId, l3.fromPortId, l3.toComponentId, l3.toPortId]).toEqual([
			'V1',
			'outlet',
			'R2',
			'port_1'
		]);
		// Its one pipe is new: the solve has nothing of it.
		expect(read(ws, 'L3')).toEqual({
			flow: null,
			ends: null,
			changed: 'pipes',
			pipes: [null],
			samePipes: false,
			fittings: false
		});
		// L2 joins the ports it was solved between again, but holds the pipe solved in L3 (no end
		// of it is an end of the solved L3 now, so its direction is not known either).
		expect(read(ws)).toMatchObject({
			flow: null,
			ends: null,
			changed: 'pipes',
			samePipes: false,
			fittings: false
		});
		expect(pipes(ws)).toEqual([['L2', 0, 1], ['L2', 1, 1], null]);
		ws.store.dispose();
	});

	it('leaves out the pipes of an end swap that kept their order: their direction is unknown', async () => {
		const ws = solvedWorkspace();
		await ws.store.solve();
		edit(ws, (p) => {
			const c = p.connections.find((x) => x.id === 'L2')!;
			[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
			[c.fromPortId, c.toPortId] = [c.toPortId, c.fromPortId];
		});
		expect(read(ws)).toMatchObject({ flow: -1, ends: -1, samePipes: true, fittings: false });
		expect(pipes(ws)).toEqual([null, null]);
		ws.store.dispose();
	});
});

describe('pump, valve, branch and boundary tables', () => {
	it('shows pump speed and efficiency as percentages and power in kW or hp', () => {
		const solved = pumpTransferSolved();
		const si = pumpTable(project, solved, SI_UNITS);
		const row = si.rows[0]!;
		expect(row.name).toBe('Transfer pump');
		expect(row.detail).toBe('Pump · P1');
		expect(row.cells).toMatchObject({
			status: 'Running',
			speed: '100',
			efficiency: '70',
			hydraulicPower: '4',
			npshMargin: '9'
		});
		expect(si.columns.find((c) => c.key === 'hydraulicPower')?.unit).toBe('kW');
		const us = pumpTable(project, solved, IMPERIAL_UNITS);
		expect(us.columns.find((c) => c.key === 'hydraulicPower')?.unit).toBe('hp');
		expect(us.rows[0]!.cells.hydraulicPower).toBe(sig4(4000 / (550 * FT * 0.45359237 * 9.80665)));
	});

	it('shows a control valve setpoint in pressure (gauge) or flow units', () => {
		const solved = pumpTransferSolved();
		const valve = solved.valveResults.V1!;
		expect(valveTable(project, solved, SI_UNITS).rows[0]!.cells).toMatchObject({
			type: 'Gate',
			state: 'Open',
			setpoint: '—',
			setpointAchieved: '—'
		});
		expect(setpointText({ ...valve, valveType: 'prv', setpoint: 200000 }, IMPERIAL_UNITS)).toBe(
			`${sig4(200000 / PSI)} psig`
		);
		expect(setpointText({ ...valve, valveType: 'fcv', setpoint: 0.01 }, SI_UNITS)).toBe('10 L/s');
	});

	it('lists a tee’s port flows, K and losses per port in port order', () => {
		const gravity = gravityBranchExample();
		const solved: SolvedState = pumpTransferSolved({
			branchResults: {
				T1: {
					branchType: 'tee',
					lossModel: 'crane',
					pattern: 'diverging from run_inlet',
					combinedPortId: 'run_inlet',
					portFlows: { branch: -0.01, run_inlet: 0.03, run_outlet: -0.02 },
					kFactors: { branch: 1.2, run_outlet: 0.1 },
					pathHeadLosses: { run_outlet: 0.05, branch: 0.6 },
					referenceVelocity: 3,
					correlation: 'Made-up correlation text',
					inCorrelationRange: false
				}
			}
		});
		const row = branchTable(gravity, solved, SI_UNITS).rows[0]!;
		expect(row.name).toBe('Distribution tee');
		expect(cellLines(row.cells.portFlows!)).toEqual([
			'Run inlet: 30',
			'Run outlet: -20',
			'Branch: -10'
		]);
		expect(cellLines(row.cells.kFactors!)).toEqual(['Run outlet: 0.1', 'Branch: 1.2']);
		expect(cellLines(row.cells.correlation!)).toEqual([
			'Made-up correlation text',
			'Outside the correlation’s range.'
		]);
	});

	it('shows boundary heads and outflows', () => {
		const rows = boundaryTable(project, pumpTransferSolved(), SI_UNITS).rows;
		expect(rows.map((r) => [r.name, r.cells.egl, r.cells.outflow])).toEqual([
			['Suction tank', '3', '20'],
			['Discharge tank', '12', '-20']
		]);
	});

	it("shows an outflow below the solve's continuity tolerance as round-off, its value kept", () => {
		const solved = pumpTransferSolved();
		const discharge = solved.boundaryResults.R2 as BoundaryResult;
		// A tank the network bypasses: −8.9e-13 m³/s against 0.02 m³/s, below RTOL × 0.02 + ATOL.
		solved.boundaryResults.R2 = { ...discharge, outflow: -8.882e-13 };
		const rows = boundaryTable(project, solved, SI_UNITS).rows;
		const cell = rows.find((r) => r.key === 'R2')!.cells.outflow as { text: string; title: string };
		expect(cell.text).toBe('≈ 0');
		expect(cell.title).toMatch(/round-off/);
		expect(rows.find((r) => r.key === 'R1')!.cells.outflow).toBe('20');
	});
});

describe('views and summaries', () => {
	it('offers views that have results', () => {
		expect(availableViews(pumpTransferSolved())).toEqual([
			'summary',
			'nodes',
			'links',
			'pumps',
			'valves',
			'boundaries',
			'methods'
		]);
		expect(availableViews(pumpTransferSolved({ pumpResults: {}, valveResults: {} }))).toEqual([
			'summary',
			'nodes',
			'links',
			'boundaries',
			'methods'
		]);
	});

	it('collects the rows of one element', () => {
		const groups = rowsForElement(project, pumpTransferSolved(), SI_UNITS, {
			kind: 'component',
			id: 'P1'
		});
		expect(groups.map((g) => [g.title, g.rows.map((r) => r.detail)])).toEqual([
			['Pump', ['Pump · P1']],
			['Ports', ['Suction', 'Discharge']]
		]);
	});

	it('finds the lowest pressure and the highest velocity', () => {
		const solved = pumpTransferSolved();
		expect(lowestPressureNode(solved, project)?.componentId).toBe('R2');
		expect(fastestLink(solved, project)).toEqual({ id: 'L2', velocity: 4 });
	});
});

describe('method versions', () => {
	it('compares dotted versions numerically', () => {
		expect(compareVersions('1.10.0', '1.9.2')).toBe(1);
		expect(compareVersions('1.0', '1.0.0')).toBe(0);
		expect(compareVersions('0.9.0', '1.0.0')).toBe(-1);
	});

	it('lists the versions after the older one up to the newer one, oldest first', () => {
		const versions = [
			{ version: '1.2.0' },
			{ version: '1.0.0' },
			{ version: '1.1.0' },
			{ version: '2.0.0' }
		];
		expect(versionsBetween(versions, '1.0.0', '1.2.0').map((v) => v.version)).toEqual([
			'1.1.0',
			'1.2.0'
		]);
		expect(versionsBetween(versions, '1.2.0', '1.0.0').map((v) => v.version)).toEqual([
			'1.1.0',
			'1.2.0'
		]);
		expect(versionsBetween(versions, '2.0.0', '2.0.0')).toEqual([]);
	});
});

describe('number display', () => {
	it('writes small and large numbers as ×10ⁿ, not e-notation', () => {
		expect(formatResultNumber(2.555e-6)).toBe('2.555×10⁻⁶');
		expect(formatResultNumber(-3.211e-24)).toBe('-3.211×10⁻²⁴');
		expect(formatResultNumber(1.5e12)).toBe('1.5×10¹²');
		expect(formatResultNumber(0.1154)).toBe('0.1154');
		expect(formatResultNumber(0)).toBe('0');
	});

	it('resolves heads and elevations to 0.01 m (or 4 significant figures where finer)', () => {
		// Made-up test input: a valve 1000 m above the datum, 0.1154 m of loss across it and a
		// velocity head of 0.33 m (the 4-significant-figure display showed all four as "1004").
		const solved = pumpTransferSolved({
			nodeResults: {
				'V1:inlet': node('V1', 'inlet', { elevation: 1000, hgl: 1003.7, egl: 1004.03 }),
				'V1:outlet': node('V1', 'outlet', { elevation: 1000, hgl: 1003.5846, egl: 1003.9146 })
			}
		});
		const si = nodeTable(project, solved, SI_UNITS).rows.map((r) => [r.cells.hgl, r.cells.egl]);
		expect(si).toEqual([
			['1003.7', '1004.03'],
			['1003.58', '1003.91']
		]);
		// In feet, 0.01 ft (finer than 0.01 m) is shown.
		const us = nodeTable(project, solved, IMPERIAL_UNITS).rows[0]!.cells;
		expect(us.egl).toBe(String(Number((1004.03 / FT).toFixed(2))));
		expect(us.elevation).toBe(String(Number((1000 / FT).toFixed(2))));
		// Small heads keep 4 significant figures.
		const small = pumpTransferSolved({
			nodeResults: { 'V1:inlet': node('V1', 'inlet', { hgl: 0.012345, egl: 0.012345 }) }
		});
		expect(nodeTable(project, small, SI_UNITS).rows[0]!.cells.hgl).toBe('0.01235');
	});

	it('shows round-off below the solver resolution as "≈ 0", with the exact value as a note', () => {
		// Made-up test input: a connection without flow whose head loss is round-off.
		const solved = pumpTransferSolved({
			linkResults: { L1: link({ flow: 0, headLoss: 8.686e-13 }) }
		});
		const cell = linkTable(project, solved, SI_UNITS).rows[0]!.cells.headLoss!;
		expect(cell).toEqual({
			text: '≈ 0',
			title: "8.686×10⁻¹³ m: round-off, below the solver's resolution"
		});
		expect(cellLines(cell)).toEqual(['≈ 0']);
		// A real small loss (above the solver's 1e-7 m) is shown.
		const real = pumpTransferSolved({ linkResults: { L1: link({ headLoss: 2.555e-6 }) } });
		expect(linkTable(project, real, SI_UNITS).rows[0]!.cells.headLoss).toBe('2.555×10⁻⁶');
	});
});

describe('connections of several pipes', () => {
	// Made-up test input: a 102.3 mm pipe then a 52.5 mm pipe; the second is transitional.
	const solved = pumpTransferSolved({
		linkResults: {
			...pumpTransferSolved().linkResults,
			L1: link({
				fittings: pumpTransferSolved().linkResults.L1!.fittings,
				velocity: 0.9,
				reynoldsNumber: 1493,
				frictionFactor: 0.0429,
				flowRegime: 'laminar',
				segments: [
					{
						index: 0,
						innerDiameter: 0.1023,
						length: 5,
						roughness: 4.6e-5,
						velocity: 0.9,
						reynoldsNumber: 1493,
						frictionFactor: 0.0429,
						flowRegime: 'laminar',
						headLoss: 0.01
					},
					{
						index: 1,
						innerDiameter: 0.0525,
						length: 5,
						roughness: 4.6e-5,
						velocity: 3.42,
						reynoldsNumber: 2909,
						frictionFactor: 0.045,
						flowRegime: 'transitional',
						headLoss: 0.5
					}
				]
			})
		},
		flags: [
			flag({
				code: 'TRANSITIONAL_FLOW',
				severity: 'warning',
				message: "connection 'L1' segment 1: Re = 2909 is in the transition range",
				connectionId: 'L1',
				details: { segmentIndex: 1, reynoldsNumber: 2909 }
			}),
			flag({
				code: 'CORRELATION_OUT_OF_RANGE',
				severity: 'warning',
				message: "connection 'L1' fitting 0 (entrance_sharp): made-up reason",
				connectionId: 'L1',
				details: { fittingIndex: 0 }
			})
		]
	});

	it('shows velocity, Re, f and regime for each pipe, numbered from 1', () => {
		const row = linkTable(project, solved, SI_UNITS).rows[0]!;
		expect(row.detail).toBe('L1 · 2 pipes');
		expect(cellLines(row.cells.velocity!)).toEqual(['Pipe 1: 0.9', 'Pipe 2: 3.42']);
		expect(cellLines(row.cells.reynoldsNumber!)).toEqual(['Pipe 1: 1493', 'Pipe 2: 2909']);
		expect(cellLines(row.cells.flowRegime!)).toEqual(['Pipe 1: Laminar', 'Pipe 2: Transitional']);
		// A connection of one pipe keeps single values.
		expect(linkTable(project, solved, SI_UNITS).rows[1]!.cells.velocity).toBe('4');
	});

	it('attaches flags to the pipe and fitting they are about', () => {
		const link = solved.linkResults.L1!;
		const segments = segmentTable('L1', link, SI_UNITS, solved.flags);
		expect(segments.rows.map((r) => [r.name, r.flags.map((f) => f.code)])).toEqual([
			['Pipe 1', []],
			['Pipe 2', ['TRANSITIONAL_FLOW']]
		]);
		const fittings = fittingTable('L1', link, SI_UNITS, undefined, solved.flags);
		expect(fittings.rows[0]!.detail).toBe('Fitting 1');
		expect(fittings.rows[0]!.flags.map((f) => f.code)).toEqual(['CORRELATION_OUT_OF_RANGE']);
		expect(segmentFlags(solved.flags, 'L1', 0)).toEqual([]);
		expect(fittingFlags(solved.flags, 'L2', 0)).toEqual([]);
	});
});

describe('pump status', () => {
	const reversal = (
		headRise: number,
		shutoffHead: number,
		extra: Record<string, number | string> = {}
	) =>
		flag({
			code: 'PUMP_FLOW_REVERSAL',
			severity: 'invalid',
			message: 'made-up',
			componentId: 'P1',
			details: { headRise, shutoffHead, ...extra }
		});

	it('tells a dead-headed pump from one the system head stops, and stays neutral otherwise', () => {
		const held = pumpResult({ status: 'no_flow', operatingFlow: 0, operatingHead: 30 });
		// The side closed off from details.closedOff (loose ends CS-1).
		expect(pumpStatusLabel(held, [reversal(30, 30, { closedOff: 'discharge' })])).toBe(
			'No flow (discharge closed off: dead-headed at shutoff head)'
		);
		expect(pumpStatusLabel(held, [reversal(30, 30, { closedOff: 'suction' })])).toBe(
			'No flow (suction closed off: dead-headed at shutoff head)'
		);
		// Without closedOff (an API before it) no side is named; this case read 'discharge' before.
		expect(pumpStatusLabel(held, [reversal(30, 30)])).toBe(
			'No flow (a side closed off: dead-headed at shutoff head)'
		);
		expect(pumpStatusLabel(held, [reversal(35, 30)])).toBe('No flow (system head above shutoff)');
		// The curve's peak not exceeded (CS-2).
		expect(pumpStatusLabel(held, [reversal(35, 30, { peakHead: 36, peakFlow: 0.01 })])).toBe(
			"No flow (system head above shutoff, not above the curve's peak)"
		);
		expect(pumpStatusLabel(held)).toBe('No flow (held at zero by its check)');
		expect(pumpStatusLabel(pumpResult())).toBe('Running');
	});

	it('names no side for a closedOff value this app does not know (loose ends CS-1)', () => {
		const held = pumpResult({ status: 'no_flow', operatingFlow: 0, operatingHead: 30 });
		// Whatever headRise says: a dead-head (30 of 30 m) or a head above the shutoff head (35 m),
		// with or without a peak, an unknown side is neither guessed nor dropped.
		for (const flags of [
			[reversal(30, 30, { closedOff: 'sideways' })],
			[reversal(35, 30, { closedOff: 'sideways' })],
			[reversal(35, 30, { closedOff: '', peakHead: 36, peakFlow: 0.01 })]
		]) {
			expect(pumpStatusParts(held, flags)).toEqual({
				state: 'no_flow',
				word: 'No flow',
				detail: '(held at zero by its check)'
			});
			expect(pumpStatusLabel(held, flags)).toBe('No flow (held at zero by its check)');
		}
	});

	it('shows no speed for an off pump', () => {
		const solved = pumpTransferSolved({
			pumpResults: { P1: pumpResult({ status: 'off', operatingFlow: 0, hydraulicPower: 0 }) }
		});
		expect(pumpTable(project, solved, SI_UNITS).rows[0]!.cells).toMatchObject({
			status: 'Off',
			speed: '—'
		});
	});
});

describe('speed-controlled pumps (CLAUDE.md D11)', () => {
	// Made-up control results: a flow setpoint of 12 L/s.
	const control = (
		state: NonNullable<PumpResult['control']>['state'],
		setpointAchieved: boolean | null = state === 'active'
	): PumpResult['control'] => ({ mode: 'flow', setpoint: 0.012, state, setpointAchieved });

	it('says whether a running pump holds its setpoint or runs at a limit of its drive', () => {
		const at = (state: Parameters<typeof control>[0], achieved?: boolean) =>
			pumpStatusLabel(pumpResult({ control: control(state, achieved) }));
		expect(at('active')).toBe('Running (holding flow setpoint)');
		expect(at('max_speed')).toBe('Running at maximum speed (setpoint not met)');
		expect(at('min_speed')).toBe('Running at minimum speed (above setpoint)');
		// At a limit the flow can still equal the setpoint, within the solver's tolerance.
		expect(at('max_speed', true)).toBe('Running at maximum speed (holding flow setpoint)');
		expect(at('min_speed', true)).toBe('Running at minimum speed (holding flow setpoint)');
		// No flow and off read as for a fixed-speed pump.
		const held = pumpResult({
			status: 'no_flow',
			operatingFlow: 0,
			control: control('no_flow', false)
		});
		expect(pumpStatusLabel(held)).toBe('No flow (held at zero by its check)');
		const off = pumpResult({ status: 'off', control: control('off', null) });
		expect(pumpStatusLabel(off)).toBe('Off');
	});

	it('states the setpoint and what the control achieved, in display units', () => {
		const text = (state: Parameters<typeof control>[0], achieved?: boolean, flow = 0.0098) =>
			pumpControlText(
				pumpResult({ operatingFlow: flow, control: control(state, achieved) }),
				IMPERIAL_UNITS
			);
		const setpoint = `${sig4(0.012 / GPM)} gpm`;
		expect(text('active')).toBe(`Flow ${setpoint}: held`);
		expect(text('max_speed')).toBe(`Flow ${setpoint}: ${sig4(0.0098 / GPM)} gpm at maximum speed`);
		expect(text('min_speed', false, 0.015)).toBe(
			`Flow ${setpoint}: ${sig4(0.015 / GPM)} gpm at minimum speed`
		);
		expect(text('max_speed', true)).toBe(`Flow ${setpoint}: held at maximum speed`);
		expect(text('no_flow', false, 0)).toBe(`Flow ${setpoint}: no flow at maximum speed`);
		expect(text('off', undefined)).toBe(`Flow ${setpoint}: not applied (pump off)`);
		expect(pumpControlText(pumpResult(), SI_UNITS)).toBe('Fixed speed');
		expect(pumpControlText(pumpResult({ control: control('active') }), SI_UNITS)).toBe(
			'Flow 12 L/s: held'
		);
	});

	it('shows a Control column only when a pump of the solve is speed-controlled', () => {
		const fixed = pumpTable(project, pumpTransferSolved(), SI_UNITS);
		expect(fixed.columns.map((c) => c.key)).not.toContain('control');
		expect(fixed.rows[0]!.cells).not.toHaveProperty('control');

		const solved = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({ speed: 0.873214, control: control('active') }),
				P2: pumpResult({ speed: 1 })
			}
		});
		const table = pumpTable(project, solved, SI_UNITS);
		expect(table.columns.map((c) => c.key).slice(0, 3)).toEqual(['status', 'control', 'flow']);
		expect(table.columns.find((c) => c.key === 'control')).toEqual({
			key: 'control',
			label: 'Control'
		});
		// The solved speed, as for any pump; the fixed pump says it is one.
		expect(table.rows.map((r) => [r.key, r.cells.status, r.cells.control, r.cells.speed])).toEqual([
			['P1', 'Running (holding flow setpoint)', 'Flow 12 L/s: held', '87.32'],
			['P2', 'Running', 'Fixed speed', '100']
		]);
	});
});

describe('Results per pump hides hydraulic power, NPSHa, NPSHr and the NPSH margin by default (docs/proposals/pumps-nits.md items 3 and 4)', () => {
	const defaultHidden = (table: Table) =>
		table.columns.filter((c) => c.hiddenByDefault).map((c) => c.key);
	/** The four columns hidden by default: item 3's three, and the margin once its ratio is shown (item 4, Q3). */
	const HIDDEN = ['hydraulicPower', 'npshAvailable', 'npshRequired', 'npshMargin'];

	it('marks exactly those four columns, with a Control column or without; every cell still holds its value', () => {
		const fixed = pumpTable(project, pumpTransferSolved(), SI_UNITS);
		expect(defaultHidden(fixed)).toEqual(HIDDEN);
		expect(fixed.columns.filter((c) => !c.hiddenByDefault).map((c) => c.key)).toEqual([
			'status',
			'flow',
			'head',
			'speed',
			'efficiency',
			'shaftPower',
			'npshMarginRatio'
		]);
		// A hint, `true` or absent: never written false.
		for (const c of fixed.columns) expect([undefined, true]).toContain(c.hiddenByDefault);
		// The trace view and the export read every cell, the hint not.
		expect(fixed.rows[0]!.cells).toMatchObject({
			hydraulicPower: '4',
			npshAvailable: '12',
			npshRequired: '3',
			npshMargin: '9',
			npshMarginRatio: '4'
		});
		const controlled = pumpTable(
			project,
			pumpTransferSolved({
				pumpResults: {
					P1: pumpResult({
						speed: 0.873214,
						control: { mode: 'flow', setpoint: 0.012, state: 'active', setpointAchieved: true }
					})
				}
			}),
			SI_UNITS
		);
		expect(controlled.columns.map((c) => c.key)).toContain('control');
		expect(defaultHidden(controlled)).toEqual(HIDDEN);
		// The trace's result values keep the four and the ratio (rowsForElement reads the table's
		// columns).
		const [pumpGroup] = rowsForElement(project, pumpTransferSolved(), SI_UNITS, {
			kind: 'component',
			id: 'P1'
		});
		expect(pumpGroup!.table.columns.map((c) => c.key)).toEqual(
			expect.arrayContaining([...HIDDEN, 'npshMarginRatio'])
		);
	});

	it('is set by no other table of the Results views but Nodes’ dynamic pressure: none of the other builders’ columns carries it, and outside the tests only results.ts, ResultsTable and the Pumps together card’s two tables name it (a guard)', () => {
		const solved = pumpTransferSolved();
		const gravity = gravityBranchExample();
		const link = solved.linkResults.L1!;
		// Nodes hides its dynamic pressure, and nothing else (the owner, 2026-12-06).
		expect(defaultHidden(nodeTable(project, solved, SI_UNITS))).toEqual(['dynamicPressure']);
		const others: [string, Table][] = [
			['links', linkTable(project, solved, SI_UNITS)],
			['segments', segmentTable('L1', link, SI_UNITS)],
			['fittings', fittingTable('L1', link, SI_UNITS)],
			['valves', valveTable(project, solved, SI_UNITS)],
			['relief valves', reliefTable(project, solved, SI_UNITS)],
			['equipment', equipmentTable(project, solved, SI_UNITS)],
			['orifices', orificeTable(project, solved, SI_UNITS)],
			['branches', branchTable(gravity, solved, SI_UNITS)],
			['boundaries', boundaryTable(project, solved, SI_UNITS)],
			['assigned flows', assignedFlowTable(project, solved, SI_UNITS, project)]
		];
		for (const [name, table] of others) {
			expect(table.columns.length, name).toBeGreaterThan(0);
			expect(defaultHidden(table), name).toEqual([]);
		}
		// Every other table of the app is built elsewhere: goal seek's and Compare's name no hint;
		// the Pumps together card's group table and Running combinations hide the NPSH margin by
		// default, their ratio shown, as Results per pump does (the owner's nit 4 and Q3, "Ratio
		// everywhere"; docs/proposals/pumps-nits.md item 4, review E-1-4; pinned in
		// pump-group-chart.test.ts and pump-group-one-off.test.ts).
		const sources = import.meta.glob<string>(
			[
				'../**/*.{ts,svelte}',
				'!../**/*.test.ts',
				'!../**/*.testing.ts',
				'!../testing/**',
				'!../api/**'
			],
			{ query: '?raw', import: 'default', eager: true }
		);
		expect(Object.keys(sources).length).toBeGreaterThan(100);
		expect(
			Object.entries(sources)
				.filter(([, text]) => text.includes('hiddenByDefault'))
				.map(([file]) => file)
				.sort()
		).toEqual([
			'../components/results/ResultsTable.svelte',
			'./pump-group-chart.ts',
			'./pump-group-one-off.ts',
			'./results.ts'
		]);
	});
});

describe('the NPSH margin ratio in Results per pump (docs/proposals/pumps-nits.md item 4, slice E)', () => {
	// Made-up results (testing/results.ts). Where the API gives a ratio it is NPSHa ÷ NPSHr, written
	// out here from the made-up NPSHa and NPSHr (PumpResult.npshMarginRatio; TSD §5.5).
	const withNpsh = (npshAvailable: number | null, npshRequired: number | null, extra = {}) =>
		pumpResult({
			npshAvailable,
			npshRequired,
			npshMargin:
				npshAvailable === null || npshRequired === null ? null : npshAvailable - npshRequired,
			npshMarginRatio:
				npshAvailable === null || npshRequired === null || npshRequired === 0
					? null
					: npshAvailable / npshRequired,
			...extra
		});
	const p1 = (pump: PumpResult, flags: Flag[] = []) =>
		pumpTransferSolved({ pumpResults: { P1: pump }, flags });
	const cavitation = flag({
		code: 'CAVITATION',
		severity: 'invalid',
		message: 'made-up',
		componentId: 'P1',
		portId: 'suction'
	});

	it('follows NPSH margin as "NPSH margin ratio", a plain number of 4 significant figures with no unit, in any units', () => {
		const solved = p1(withNpsh(12.82347, 10));
		for (const units of [SI_UNITS, IMPERIAL_UNITS]) {
			const table = pumpTable(project, solved, units);
			const keys = table.columns.map((c) => c.key);
			expect(keys.indexOf('npshMarginRatio')).toBe(keys.indexOf('npshMargin') + 1);
			expect(keys.at(-1)).toBe('npshMarginRatio');
			// No unit: a ratio of two heads, the same in every unit system. Its heading on two
			// lines, "NPSH margin" over "ratio" (pumps-nits.md §11, leftover L4; moved from the
			// same toEqual without `heading`); its label everywhere else.
			expect(table.columns.find((c) => c.key === 'npshMarginRatio')).toEqual({
				key: 'npshMarginRatio',
				label: 'NPSH margin ratio',
				numeric: true,
				heading: ['NPSH margin', 'ratio']
			});
			// The API's value, 12.82347 ÷ 10, to 4 significant figures: not a percentage.
			expect(table.rows[0]!.cells.npshMarginRatio).toBe('1.282');
			expect(table.rows[0]!.cells.npshMarginRatio).toBe(sig4(12.82347 / 10));
		}
	});

	it('shows a ratio below 1, or a negative one, as the API gives it, and sorts by it as a number', () => {
		// Below 1: NPSHa 8.5234 m against NPSHr 10 m. Negative: NPSHa −1.5 m against NPSHr 3 m.
		for (const [a, r, shown] of [
			[8.5234, 10, '0.8523'],
			[-1.5, 3, '-0.5']
		] as const) {
			const cell = pumpTable(project, p1(withNpsh(a, r), [cavitation]), SI_UNITS).rows[0]!.cells
				.npshMarginRatio;
			expect(cell).toBe(shown);
			expect(cell).toBe(sig4(a / r));
		}
		const rows: Row[] = [4, 0.8523, 1.282].map((ratio, i) => ({
			key: `P${i}`,
			element: { kind: 'component', id: `P${i}` },
			name: `P${i}`,
			detail: '',
			cells: { npshMarginRatio: sig4(ratio) },
			flags: []
		}));
		expect(
			sortRows(rows, { key: 'npshMarginRatio', direction: 'ascending' }).map((r) => r.key)
		).toEqual(['P1', 'P2', 'P0']);
	});

	// Moved (pumps-nits.md §11, L1): NPSHr 0 with a margin of 0 or more no longer reads a bare
	// "—"; its second line gives the margin, at greater strictness (the whole cell, below), and a
	// ratio the API cannot give with NPSHr above 0 stays a bare "—".
	it('reads a bare "—" where the API gives no ratio and the pump does not cavitate: no NPSHr curve, no vapor pressure, off, or NPSHr above 0 with no ratio; NPSHr 0 with a margin of 0 or more reads "—" and its margin', () => {
		const cases: [string, PumpResult][] = [
			['no NPSHr curve', withNpsh(12, null)],
			['no vapor pressure', withNpsh(null, 3, { suctionAbsolutePressure: null })],
			['off', withNpsh(null, null, { status: 'off', operatingFlow: 0, speed: 0 })],
			// The quotient not finite with NPSHr above 0 (practically unreachable): nothing to say.
			['NPSHr above 0, no ratio', withNpsh(12, 3, { npshMarginRatio: null })]
		];
		for (const [name, pump] of cases) {
			expect(pumpTable(project, p1(pump), SI_UNITS).rows[0]!.cells.npshMarginRatio, name).toBe('—');
		}
		// NPSHr 0 at the operating flow, NPSHa 5 m: a margin of 5 m and no ratio. No cavitation is
		// claimed where there is none.
		const zero = pumpTable(project, p1(withNpsh(5, 0)), SI_UNITS).rows[0]!;
		expect(zero.cells.npshMargin).toBe('5');
		const lines = cellLines(zero.cells.npshMarginRatio!);
		expect(lines).toEqual(['—', 'NPSHr 0: NPSH margin 5 m']);
		expect(lines[0]).toBe('—');
		expect(lines.join(' ')).not.toMatch(/cavitat/i);
	});

	it('names the cavitation and the margin where the API gives no ratio but the margin is negative (NPSHr 0; corpus unit_rich1090 PU2), never a bare "—"', () => {
		// NPSHr 0 at the operating flow, NPSHa −2.521 m: the margin −2.521 m, no ratio, and
		// CAVITATION raised (API review A1/B1). A null ratio is no sign of a safe margin.
		const solved = p1(withNpsh(-2.521, 0), [cavitation]);
		expect(solved.pumpResults.P1!.npshMarginRatio).toBeNull();
		const si = pumpTable(project, solved, SI_UNITS).rows[0]!;
		expect(si.cells).toHaveProperty('npshMarginRatio');
		const cell = si.cells.npshMarginRatio!;
		expect(cellLines(cell)).not.toEqual(['—']);
		expect(cellLines(cell).join(' ')).toMatch(/cavitat/i);
		expect(cellLines(cell).join(' ')).toMatch(/[-−]2\.521/);
		// The margin in the display units: −2.521 m ÷ 0.3048 m/ft.
		const us = pumpTable(project, solved, IMPERIAL_UNITS).rows[0]!.cells.npshMarginRatio!;
		expect(sig4(-2.521 / FT)).toBe('-8.271');
		expect(cellLines(us).join(' ')).toMatch(/[-−]8\.271/);
		// The cue never sorts as text among the ratios' numbers.
		expect(typeof sortValue(cell)).not.toBe('string');
	});
});

describe('a pump that cavitates with no NPSH margin ratio ranks below every ratio, in the sort and the Summary’s extreme (docs/proposals/pumps-nits.md item 4; review E-0-1, E-1-1)', () => {
	// Made-up results (testing/results.ts). The booster's NPSHr is 0 at its flow and its NPSHa
	// −2.521 m, so its margin is −2.521 m, it has no ratio and it cavitates (corpus unit_rich1090
	// PU2): NPSHa ÷ NPSHr with NPSHa < 0 and NPSHr → 0⁺ tends to −∞, below every ratio given. A null
	// ratio is no sign of a safe margin (API review A1/B1).
	const cavitating = (values: Partial<PumpResult> = {}) =>
		pumpResult({
			npshAvailable: -2.521,
			npshRequired: 0,
			npshMargin: -2.521,
			npshMarginRatio: null,
			...values
		});
	/** The pump transfer example with pumps after P1, in the stored project's order. */
	function withPumps(names: string[]): { project: Project; ids: string[] } {
		let p = pumpTransferExample();
		const ids: string[] = [];
		for (const name of names) {
			const pump = createComponent('pump', p, { name });
			p = insertComponentInConnection(p, 'L3', pump);
			ids.push(pump.id);
		}
		const order = p.components.map((c) => c.id);
		// Each new pump after P1 and after the one before it, as the table orders them.
		expect(ids.map((id) => order.indexOf(id))).toEqual(
			[...ids.map((id) => order.indexOf(id))].sort((a, b) => a - b)
		);
		expect(order.indexOf('P1')).toBeLessThan(order.indexOf(ids[0]!));
		return { project: p, ids };
	}
	const sorted = (rows: readonly Row[], direction: 'ascending' | 'descending') =>
		sortRows(rows, { key: 'npshMarginRatio', direction }).map((r) => r.key);

	it('names the pump that cavitates with no ratio as the smallest, with no ratio, ahead of one with a ratio', () => {
		const { project: two, ids } = withPumps(['Booster pump']);
		const booster = ids[0]!;
		const solved = pumpTransferSolved({
			pumpResults: { P1: pumpResult(), [booster]: cavitating() }
		});
		expect(smallestNpshMarginRatio(solved, two)).toEqual({ id: booster, ratio: null });
		// Whichever order the results arrive in.
		const reversed = pumpTransferSolved({
			pumpResults: { [booster]: cavitating(), P1: pumpResult() }
		});
		expect(smallestNpshMarginRatio(reversed, two)).toEqual({ id: booster, ratio: null });
	});

	it('names a lone pump that cavitates with no ratio, so the Summary keeps an NPSH extreme', () => {
		const solved = pumpTransferSolved({ pumpResults: { P1: cavitating() } });
		expect(smallestNpshMarginRatio(solved, project)).toEqual({ id: 'P1', ratio: null });
	});

	it('sorts that pump first, smallest first, and last among the values, largest first; a bare "—" last either way', () => {
		// The third pump has no NPSHr curve: no margin, no ratio, nothing to say.
		const { project: three, ids } = withPumps(['Booster pump', 'Spare pump']);
		const [booster, spare] = ids as [string, string];
		const solved = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult(),
				[booster]: cavitating(),
				[spare]: pumpResult({ npshRequired: null, npshMargin: null, npshMarginRatio: null })
			}
		});
		const table = pumpTable(three, solved, SI_UNITS);
		expect(cellLines(table.rows.find((r) => r.key === spare)!.cells.npshMarginRatio!)).toEqual([
			'—'
		]);
		expect(sorted(table.rows, 'ascending')).toEqual([booster, 'P1', spare]);
		expect(sorted(table.rows, 'descending')).toEqual(['P1', booster, spare]);
		// The extreme and the sorted table's first row are one pump.
		expect(smallestNpshMarginRatio(solved, three)?.id).toBe(sorted(table.rows, 'ascending')[0]);
	});

	// Moved (pumps-nits.md §11, L1; critique CR-OWNER-3): equal infinite keys are ranked by their
	// margins, the most negative first smallest first, as the card's extremes rank them; the table's
	// order is the last resort. Before, the table's order decided ([booster, second]).
	it('ranks several such pumps by their margin, the most negative first, the first of them the extreme, with no NaN from equal keys', () => {
		const { project: three, ids } = withPumps(['Booster pump', 'Second booster']);
		const [booster, second] = ids as [string, string];
		// The second booster's margin is the more negative (−4 m against −2.521 m): it is first,
		// and the extreme and the first row stay one pump.
		const solved = pumpTransferSolved({
			pumpResults: {
				[second]: cavitating({ npshAvailable: -4, npshMargin: -4 }),
				P1: pumpResult({ npshAvailable: 6, npshRequired: 3.7, npshMarginRatio: 6 / 3.7 }),
				[booster]: cavitating()
			}
		});
		const table = pumpTable(three, solved, SI_UNITS);
		expect(sorted(table.rows, 'ascending')).toEqual([second, booster, 'P1']);
		expect(sorted(table.rows, 'descending')).toEqual(['P1', booster, second]);
		expect(smallestNpshMarginRatio(solved, three)).toEqual({ id: second, ratio: null });
	});

	// Moved (pumps-nits.md §11, L1): a pump with no ratio and a margin above 0 (NPSHr 0) is now
	// ranked, above every ratio, its NPSHa ÷ 0⁺ tending to +∞, its margin its tie; before it was
	// "—", unranked, with no extreme (sortKeys undefined, not sortable, the extreme null).
	it('makes a column of only such pumps sortable, and ranks a pump with no ratio and a margin of 0 or more above every ratio, by its margin', () => {
		const lone = pumpTable(
			project,
			pumpTransferSolved({ pumpResults: { P1: cavitating() } }),
			SI_UNITS
		);
		expect(sortableColumn(lone.rows, 'npshMarginRatio')).toBe(true);
		// NPSHr 0 with NPSHa 5 m: no ratio, a margin of 5 m, no cavitation: "—" and its margin,
		// ranked as +∞ with its margin to break a tie, and the extreme where it is the only pump.
		const safe = pumpResult({
			npshAvailable: 5,
			npshRequired: 0,
			npshMargin: 5,
			npshMarginRatio: null
		});
		const solved = pumpTransferSolved({ pumpResults: { P1: safe } });
		const row = pumpTable(project, solved, SI_UNITS).rows[0]!;
		expect(row.sortKeys).toEqual({ npshMarginRatio: Number.POSITIVE_INFINITY });
		expect(row.sortTies).toEqual({ npshMarginRatio: 5 });
		expect(sortableColumn([row], 'npshMarginRatio')).toBe(true);
		expect(smallestNpshMarginRatio(solved, project)).toEqual({ id: 'P1', ratio: null });
	});
});

describe('a pump with NPSHr 0 that does not cavitate gives its NPSH margin in the ratio’s place, and ranks above every ratio (pumps-nits.md §11, leftovers L1 and L2)', () => {
	// Made-up results (testing/results.ts). NPSHr 0 at the operating flow with NPSHa 5 m: the API
	// gives no ratio (NPSHa ÷ 0), a margin of 5 m (NPSHa − 0) and no CAVITATION flag; its NPSHa ÷
	// NPSHr, NPSHa over NPSHr → 0⁺, tends to +∞ (pumps-nits.md §7.1).
	const safe = (values: Partial<PumpResult> = {}) =>
		pumpResult({
			npshAvailable: 5,
			npshRequired: 0,
			npshMargin: 5,
			npshMarginRatio: null,
			...values
		});
	const cavitating = (margin = -2.521) =>
		pumpResult({
			npshAvailable: margin,
			npshRequired: 0,
			npshMargin: margin,
			npshMarginRatio: null
		});
	const noCurve = () => pumpResult({ npshRequired: null, npshMargin: null, npshMarginRatio: null });
	function withPumps(names: string[]): { project: Project; ids: string[] } {
		let p = pumpTransferExample();
		const ids: string[] = [];
		for (const name of names) {
			const pump = createComponent('pump', p, { name });
			p = insertComponentInConnection(p, 'L3', pump);
			ids.push(pump.id);
		}
		const order = p.components.map((c) => c.id);
		// The table's order: P1, then each pump added, in turn.
		expect(['P1', ...ids].map((id) => order.indexOf(id))).toEqual(
			['P1', ...ids].map((id) => order.indexOf(id)).sort((a, b) => a - b)
		);
		return { project: p, ids };
	}
	const sorted = (rows: readonly Row[], direction: 'ascending' | 'descending') =>
		sortRows(rows, { key: 'npshMarginRatio', direction }).map((r) => r.key);

	it('reads "—" and then "NPSHr 0: NPSH margin 5 m" (16.4 ft in US units), in Results per pump and Build’s strip', () => {
		const solved = pumpTransferSolved({ pumpResults: { P1: safe() } });
		const row = pumpTable(project, solved, SI_UNITS).rows[0]!;
		expect(cellLines(row.cells.npshMarginRatio!)).toEqual(['—', 'NPSHr 0: NPSH margin 5 m']);
		// 5 m ÷ 0.3048 m/ft = 16.404 ft, to 4 significant figures.
		expect(sig4(5 / FT)).toBe('16.4');
		const us = pumpTable(project, solved, IMPERIAL_UNITS).rows[0]!;
		expect(cellLines(us.cells.npshMarginRatio!)).toEqual([
			'—',
			`NPSHr 0: NPSH margin ${sig4(5 / FT)} ft`
		]);
		// Build's strip reads the cell: the ratio's item is kept, with both lines.
		const strip = elementSummary(project, solved, SI_UNITS, { kind: 'component', id: 'P1' })!;
		expect(strip.items.map((i) => i.key)).toEqual(['status', 'flow', 'head', 'npshMarginRatio']);
		expect(cellLines(strip.items[3]!.cell)).toEqual(['—', 'NPSHr 0: NPSH margin 5 m']);
		// No cavitation is claimed where there is none.
		expect(cellLines(row.cells.npshMarginRatio!).join(' ')).not.toMatch(/cavitat/i);
	});

	it('sorts above every ratio (NPSHa ÷ 0⁺ → +∞) and below none, smallest first: the cavitating pump, the ratios, then NPSHr 0, then a bare "—"; largest first the exact reverse, the bare "—" still last', () => {
		const { project: four, ids } = withPumps(['Booster pump', 'Spare pump', 'Third pump']);
		const [booster, spare, third] = ids as [string, string, string];
		const solved = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult(),
				[booster]: safe(),
				[spare]: noCurve(),
				[third]: cavitating()
			}
		});
		const table = pumpTable(four, solved, SI_UNITS);
		expect(sorted(table.rows, 'ascending')).toEqual([third, 'P1', booster, spare]);
		expect(sorted(table.rows, 'descending')).toEqual([booster, 'P1', third, spare]);
		// A margin of exactly 0 with NPSHr 0: the ratio at which any pump's margin is 0, 1, between
		// ratios of 0.999 and 1.001.
		const zero = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({ npshMarginRatio: 1.001 }),
				[booster]: safe({ npshAvailable: 0, npshMargin: 0 }),
				[spare]: pumpResult({ npshMarginRatio: 0.999 }),
				[third]: pumpResult()
			}
		});
		expect(sorted(pumpTable(four, zero, SI_UNITS).rows, 'ascending')).toEqual([
			spare,
			booster,
			'P1',
			third
		]);
	});

	it('ranks equal infinite keys by their margins, not the table’s order (critique CR-OWNER-3)', () => {
		const { project: five, ids } = withPumps(['Pump A', 'Pump B', 'Pump C', 'Pump D']);
		const [a, b, c, d] = ids as [string, string, string, string];
		// A at −0.5 m and B at −8 m cavitate, in that table order; C at 10 m and D at 0.5 m have
		// NPSHr 0, in that order; P1 a ratio of 4.
		const solved = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult(),
				[a]: cavitating(-0.5),
				[b]: cavitating(-8),
				[c]: safe({ npshAvailable: 10, npshMargin: 10 }),
				[d]: safe({ npshAvailable: 0.5, npshMargin: 0.5 })
			}
		});
		const table = pumpTable(five, solved, SI_UNITS);
		expect(sorted(table.rows, 'ascending')).toEqual([b, a, 'P1', d, c]);
		// Largest first, the exact reverse: B last among the values.
		expect(sorted(table.rows, 'descending')).toEqual([c, d, 'P1', a, b]);
		expect(smallestNpshMarginRatio(solved, five)).toEqual({ id: b, ratio: null });
	});

	it('is the Summary’s smallest ratio only where no pump has a smaller one, with no ratio', () => {
		const lone = pumpTransferSolved({ pumpResults: { P1: safe() } });
		expect(smallestNpshMarginRatio(lone, project)).toEqual({ id: 'P1', ratio: null });
		const { project: two, ids } = withPumps(['Booster pump']);
		const both = pumpTransferSolved({ pumpResults: { P1: safe(), [ids[0]!]: pumpResult() } });
		expect(smallestNpshMarginRatio(both, two)).toEqual({ id: ids[0], ratio: 4 });
	});

	it('names, as the Summary’s smallest ratio, the first row of Results per pump sorted by it, where two ratios show alike: the values shown, then the table’s order (leftover L2)', () => {
		const { project: two, ids } = withPumps(['Booster pump']);
		const booster = ids[0]!;
		// 1.28204 and 1.28196 both show as 1.282, to 4 significant figures: the API's 1.28196 is the
		// smaller, but the table compares what it shows, and its order puts P1 first.
		expect([sig4(1.28204), sig4(1.28196)]).toEqual(['1.282', '1.282']);
		const solved = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({ npshMarginRatio: 1.28204 }),
				[booster]: pumpResult({ npshMarginRatio: 1.28196 })
			}
		});
		const table = pumpTable(two, solved, SI_UNITS);
		expect(table.rows.map((r) => r.cells.npshMarginRatio)).toEqual(['1.282', '1.282']);
		expect(sorted(table.rows, 'ascending')[0]).toBe('P1');
		expect(smallestNpshMarginRatio(solved, two)).toEqual({ id: 'P1', ratio: 1.28204 });
	});
});

describe('a note line’s trailing value and unit, one unbreakable span (pumps-nits.md §11, leftover L3)', () => {
	it('splits a note before its trailing number and unit, and gives a line without them whole; the words unchanged', () => {
		for (const [line, parts] of [
			[
				'Cavitates (NPSHr 0): NPSH margin -2.521 m',
				['Cavitates (NPSHr 0): NPSH margin ', '-2.521 m']
			],
			['NPSHr 0: NPSH margin 16.4 ft', ['NPSHr 0: NPSH margin ', '16.4 ft']],
			['Cavitates: NPSH margin -1.5e-5 kPa(g)', ['Cavitates: NPSH margin ', '-1.5e-5 kPa(g)']],
			['No value here', ['No value here', '']],
			['ends in 12', ['ends in 12', '']]
		] as const) {
			expect(noteParts(line), line).toEqual(parts);
			expect(noteParts(line).join(''), line).toBe(line);
		}
	});
});

describe('pump status as a pill and its qualifier (docs/proposals/pumps-nits.md item 2)', () => {
	const reversal = (
		headRise: number,
		shutoffHead: number,
		extra: Record<string, number | string> = {}
	) =>
		flag({
			code: 'PUMP_FLOW_REVERSAL',
			severity: 'invalid',
			message: 'made-up',
			componentId: 'P1',
			details: { headRise, shutoffHead, ...extra }
		});
	// Made-up control results (CLAUDE.md D11): a flow setpoint of 12 L/s.
	const control = (
		state: NonNullable<PumpResult['control']>['state'],
		setpointAchieved: boolean | null = state === 'active'
	): PumpResult['control'] => ({ mode: 'flow', setpoint: 0.012, state, setpointAchieved });
	const noFlow = pumpResult({ status: 'no_flow', operatingFlow: 0, operatingHead: 30 });
	// Every label pumpStatusLabel gives, by the API's status, the state word in the pill and the
	// qualifier after it as plain text; the label written out, so a word that moves fails here.
	const LABELS: {
		result: PumpResult;
		flags: Flag[];
		parts: { state: string; word: string; detail: string };
		label: string;
	}[] = [
		{
			result: pumpResult(),
			flags: [],
			parts: { state: 'running', word: 'Running', detail: '' },
			label: 'Running'
		},
		{
			result: pumpResult({ control: control('active') }),
			flags: [],
			parts: { state: 'running', word: 'Running', detail: '(holding flow setpoint)' },
			label: 'Running (holding flow setpoint)'
		},
		{
			result: pumpResult({ control: control('max_speed') }),
			flags: [],
			parts: { state: 'running', word: 'Running', detail: 'at maximum speed (setpoint not met)' },
			label: 'Running at maximum speed (setpoint not met)'
		},
		{
			result: pumpResult({ control: control('max_speed', true) }),
			flags: [],
			parts: {
				state: 'running',
				word: 'Running',
				detail: 'at maximum speed (holding flow setpoint)'
			},
			label: 'Running at maximum speed (holding flow setpoint)'
		},
		{
			result: pumpResult({ control: control('min_speed') }),
			flags: [],
			parts: { state: 'running', word: 'Running', detail: 'at minimum speed (above setpoint)' },
			label: 'Running at minimum speed (above setpoint)'
		},
		{
			result: pumpResult({ control: control('min_speed', true) }),
			flags: [],
			parts: {
				state: 'running',
				word: 'Running',
				detail: 'at minimum speed (holding flow setpoint)'
			},
			label: 'Running at minimum speed (holding flow setpoint)'
		},
		{
			result: pumpResult({ status: 'off', operatingFlow: 0 }),
			flags: [],
			parts: { state: 'off', word: 'Off', detail: '' },
			label: 'Off'
		},
		{
			result: noFlow,
			flags: [reversal(35, 30)],
			parts: { state: 'no_flow', word: 'No flow', detail: '(system head above shutoff)' },
			label: 'No flow (system head above shutoff)'
		},
		{
			result: noFlow,
			flags: [reversal(35, 30, { peakHead: 36, peakFlow: 0.01 })],
			parts: {
				state: 'no_flow',
				word: 'No flow',
				detail: "(system head above shutoff, not above the curve's peak)"
			},
			label: "No flow (system head above shutoff, not above the curve's peak)"
		},
		{
			result: noFlow,
			flags: [reversal(30, 30, { closedOff: 'discharge' })],
			parts: {
				state: 'no_flow',
				word: 'No flow',
				detail: '(discharge closed off: dead-headed at shutoff head)'
			},
			label: 'No flow (discharge closed off: dead-headed at shutoff head)'
		},
		{
			result: noFlow,
			flags: [reversal(30, 30, { closedOff: 'suction' })],
			parts: {
				state: 'no_flow',
				word: 'No flow',
				detail: '(suction closed off: dead-headed at shutoff head)'
			},
			label: 'No flow (suction closed off: dead-headed at shutoff head)'
		},
		{
			// A side not named: an API without details.closedOff (loose ends CS-1); this read
			// 'discharge closed off' before.
			result: noFlow,
			flags: [reversal(30, 30)],
			parts: {
				state: 'no_flow',
				word: 'No flow',
				detail: '(a side closed off: dead-headed at shutoff head)'
			},
			label: 'No flow (a side closed off: dead-headed at shutoff head)'
		},
		{
			// Both sides closed off: the API gives the shutoff head alone (such a pump has no
			// result; a reader that passes one reads this).
			result: noFlow,
			flags: [
				flag({
					code: 'PUMP_FLOW_REVERSAL',
					severity: 'invalid',
					message: 'made-up',
					componentId: 'P1',
					details: { shutoffHead: 30, closedOff: 'both' }
				})
			],
			parts: { state: 'no_flow', word: 'No flow', detail: '(both sides closed off)' },
			label: 'No flow (both sides closed off)'
		},
		{
			result: noFlow,
			flags: [],
			parts: { state: 'no_flow', word: 'No flow', detail: '(held at zero by its check)' },
			label: 'No flow (held at zero by its check)'
		},
		{
			// Running at exactly zero flow, at its shutoff head (on behind a closed valve, say): the
			// API's word with what holds, green as any running pump (review item 3, C).
			result: pumpResult({ operatingFlow: 0, operatingHead: 30 }),
			flags: [],
			parts: { state: 'running', word: 'Running', detail: '(no flow: at its shutoff head)' },
			label: 'Running (no flow: at its shutoff head)'
		},
		{
			// A speed-controlled pump dead-ended at its maximum speed (CLAUDE.md D11 rule A0): its
			// speed words kept, every one true, and the same qualifier after them.
			result: pumpResult({ operatingFlow: 0, operatingHead: 30, control: control('max_speed') }),
			flags: [],
			parts: {
				state: 'running',
				word: 'Running',
				detail: 'at maximum speed (setpoint not met) (no flow: at its shutoff head)'
			},
			label: 'Running at maximum speed (setpoint not met) (no flow: at its shutoff head)'
		},
		{
			// A status this app does not know (the API's enum has three): humanized, toned as
			// unknown.
			result: pumpResult({ status: 'surging_hard' as PumpResult['status'] }),
			flags: [],
			parts: { state: 'unknown', word: 'Surging hard', detail: '' },
			label: 'Surging hard'
		}
	];

	it('gives each of the 17 labels as its state word and the qualifier after it', () => {
		expect(new Set(LABELS.map((c) => c.label)).size).toBe(17);
		for (const { result, flags, parts, label } of LABELS) {
			expect(pumpStatusParts(result, flags), label).toEqual(parts);
		}
		// A running pump whose control is in no state of a running pump reads as plain Running, as
		// its label does.
		expect(pumpStatusParts(pumpResult({ control: control('off', null) }))).toEqual({
			state: 'running',
			word: 'Running',
			detail: ''
		});
	});

	it('joins the word and its qualifier into the label, word for word, everywhere it is used', () => {
		for (const { result, flags, parts, label } of LABELS) {
			expect(pumpStatusLabel(result, flags)).toBe(label);
			expect(parts.detail ? `${parts.word} ${parts.detail}` : parts.word).toBe(label);
			// The per-pump table's cell is the label: its words unchanged by the pill.
			const solved = pumpTransferSolved({ pumpResults: { P1: result }, flags });
			expect(pumpTable(project, solved, SI_UNITS).rows[0]!.cells.status, label).toBe(label);
		}
	});

	it("tints the pill by the state alone: green running, slate off, red no flow, slate for one it does not know; never by the row's flags", () => {
		expect(PUMP_STATUS_TONES).toEqual({
			running: 'bg-green-200 text-green-900',
			off: 'bg-slate-200 text-slate-700',
			no_flow: 'bg-red-200 text-red-950',
			unknown: 'bg-slate-200 text-slate-700'
		});
		// A cavitating pump stays a running one: its flag is on the line under its row.
		const cavitating = flag({
			code: 'CAVITATION',
			severity: 'invalid',
			message: 'made-up',
			componentId: 'P1'
		});
		expect(pumpStatusParts(pumpResult(), [cavitating]).state).toBe('running');
	});
});

describe('a pump running at exactly zero flow says so: "Running (no flow: at its shutoff head)" (review item 3, C)', () => {
	// The shared fixture's real API responses (apps/api/tests/fixtures/pump_groups_input.py).
	interface FixtureCase {
		name: string;
		project: Project;
		solve: { solvedState: SolvedState };
	}
	const solvedOf = (name: string) =>
		(groupFixture.cases as unknown as FixtureCase[]).find((c) => c.name === name)!.solve
			.solvedState;
	const flagsOf = (s: SolvedState, id: string) =>
		flagsForElement(s.flags, { kind: 'component', id });
	/** D6: the same head within 0.5 % or 0.01 m, whichever is looser. */
	const sameHead = (a: number, b: number) => Math.abs(a - b) <= Math.max(0.005 * Math.abs(b), 0.01);

	it('on lineups-closed-leg, PB (on, behind the isolated valve VB) reads so, green; PA, which carries flow, reads Running', () => {
		const solved = solvedOf('lineups-closed-leg');
		const pb = solved.pumpResults.PB!;
		const pa = solved.pumpResults.PA!;
		// The premise, as the API reports it: running at exactly zero flow at its shutoff head.
		expect([pb.status, pb.operatingFlow, pb.control]).toEqual(['running', 0, null]);
		expect(sameHead(pb.operatingHead, pb.shutoffHead.head)).toBe(true);
		expect(pumpStatusParts(pb, flagsOf(solved, 'PB'))).toEqual({
			state: 'running',
			word: 'Running',
			detail: '(no flow: at its shutoff head)'
		});
		expect(pumpStatusLabel(pb, flagsOf(solved, 'PB'))).toBe(
			'Running (no flow: at its shutoff head)'
		);
		expect(PUMP_STATUS_TONES[pumpStatusParts(pb).state]).toBe('bg-green-200 text-green-900');
		// Its flag (NPSHr extrapolated to zero flow) changes nothing: the words are by state and flow.
		expect(flagsOf(solved, 'PB').map((f) => f.code)).toEqual(['PUMP_OUTSIDE_CURVE']);
		expect(pumpStatusLabel(pb)).toBe('Running (no flow: at its shutoff head)');
		expect(pa.operatingFlow).toBeGreaterThan(0);
		expect(pumpStatusParts(pa, flagsOf(solved, 'PA'))).toEqual({
			state: 'running',
			word: 'Running',
			detail: ''
		});
		// The results strip and the per-pump table read the same words.
		const closedLeg = (groupFixture.cases as unknown as FixtureCase[]).find(
			(c) => c.name === 'lineups-closed-leg'
		)!.project;
		const table = pumpTable(closedLeg, solved, SI_UNITS);
		expect(table.rows.map((r) => [r.key, r.cells.status])).toEqual([
			['PA', 'Running'],
			['PB', 'Running (no flow: at its shutoff head)']
		]);
	});

	it('on no-duty, PU2 (fixed speed, at 68.5 %) at exactly zero flow reads so too', () => {
		const solved = solvedOf('no-duty');
		const pu2 = solved.pumpResults.PU2!;
		expect([pu2.status, pu2.operatingFlow, pu2.speed]).toEqual(['running', 0, 0.685]);
		expect(sameHead(pu2.operatingHead, pu2.shutoffHead.head)).toBe(true);
		expect(pumpStatusLabel(pu2, flagsOf(solved, 'PU2'))).toBe(
			'Running (no flow: at its shutoff head)'
		);
		expect(pumpStatusLabel(solved.pumpResults.PU1!, flagsOf(solved, 'PU1'))).toBe('Running');
	});

	it('a speed-controlled pump dead-ended at its maximum speed keeps its speed words, the qualifier after them', () => {
		// Synthetic, and labelled so: the fixture's PB with a flow setpoint of 24 L/s it cannot
		// meet, at its maximum speed (CLAUDE.md D11 rule A0). No fixture response has one.
		const solved = solvedOf('lineups-closed-leg');
		const pb: PumpResult = {
			...solved.pumpResults.PB!,
			control: { mode: 'flow', setpoint: 0.024, state: 'max_speed', setpointAchieved: false }
		};
		expect(pumpStatusParts(pb)).toEqual({
			state: 'running',
			word: 'Running',
			detail: 'at maximum speed (setpoint not met) (no flow: at its shutoff head)'
		});
		expect(pumpStatusLabel(pb)).toBe(
			'Running at maximum speed (setpoint not met) (no flow: at its shutoff head)'
		);
	});

	it('leaves every other word as it was: no flow, off, and a running pump with any flow at all', () => {
		// The fixture's dead-headed PB, held at zero flow: the system head above its shutoff head.
		const held = solvedOf('dead-headed');
		expect(held.pumpResults.PB!.status).toBe('no_flow');
		expect(pumpStatusLabel(held.pumpResults.PB!, flagsOf(held, 'PB'))).toBe(
			'No flow (system head above shutoff)'
		);
		expect(pumpStatusLabel(held.pumpResults.PA!, flagsOf(held, 'PA'))).toBe('Running');
		expect(pumpStatusLabel(pumpResult({ status: 'off', operatingFlow: 0 }))).toBe('Off');
		expect(pumpStatusLabel(pumpResult({ status: 'no_flow', operatingFlow: 0 }))).toBe(
			'No flow (held at zero by its check)'
		);
		// A flow the API reports, however small, is a flow (it zeroes round-off itself); -0 is zero.
		expect(pumpStatusLabel(pumpResult({ operatingFlow: 1e-12 }))).toBe('Running');
		expect(pumpStatusLabel(pumpResult({ operatingFlow: -1e-12 }))).toBe('Running');
		expect(pumpStatusLabel(pumpResult({ operatingFlow: -0 }))).toBe(
			'Running (no flow: at its shutoff head)'
		);
	});
});

describe('branch velocity basis', () => {
	const gravity = gravityBranchExample();
	// Made-up test inputs for tee T1.
	const crane: BranchResult = {
		branchType: 'tee',
		lossModel: 'crane',
		pattern: 'diverging from run_inlet',
		combinedPortId: 'run_inlet',
		portFlows: { branch: -0.01, run_inlet: 0.03, run_outlet: -0.02 },
		kFactors: { branch: 1.2, run_outlet: 3e-24 },
		pathHeadLosses: { run_outlet: 0.05, branch: 0.6 },
		referenceVelocity: 4.233,
		correlation: 'Made-up correlation text',
		inCorrelationRange: true
	};

	it('gives the combined-flow velocity for Crane, and labels the pattern', () => {
		const solved = pumpTransferSolved({ branchResults: { T1: crane } });
		const row = branchTable(gravity, solved, SI_UNITS).rows[0]!;
		expect(row.cells.pattern).toBe('Diverging from run inlet');
		expect(cellLines(row.cells.kVelocity!)).toEqual(['Combined flow: 4.233']);
		expect(cellLines(row.cells.kFactors!)).toEqual(['Run outlet: ≈ 0', 'Branch: 1.2']);
		expect([...branchBases(solved)]).toEqual(['combined']);
	});

	it('gives the combined-flow velocity for the flagged Darby fallback too', () => {
		// The API's numbers for the reference case tee_crane_bullhead_fallback: it reports the
		// fallback's K on the combined-flow velocity, so K·v_ref²/2g is each path's loss (the legs'
		// own velocities, 3.6 and 3.7 m/s, would give 24-28 % less).
		const darby: BranchResult = {
			...crane,
			pattern: 'diverging from branch',
			combinedPortId: 'branch',
			referenceVelocity: 4.233140837294456,
			portFlows: { run_inlet: -0.017, run_outlet: -0.018, branch: 0.035 },
			kFactors: { run_inlet: 0.787149, run_outlet: 0.831654 },
			pathHeadLosses: { run_inlet: 0.71917, run_outlet: 0.759832 }
		};
		for (const port of ['run_inlet', 'run_outlet'] as const) {
			const k = darby.kFactors[port]!;
			const loss = (k * darby.referenceVelocity ** 2) / (2 * 9.80665);
			expect(Math.abs(loss - darby.pathHeadLosses[port]!)).toBeLessThan(1e-5);
		}
		const solved = pumpTransferSolved({
			branchResults: { T1: darby },
			nodeResults: {
				'T1:run_inlet': node('T1', 'run_inlet', { velocity: 3.6 }),
				'T1:run_outlet': node('T1', 'run_outlet', { velocity: 3.7 }),
				'T1:branch': node('T1', 'branch', { velocity: 4.233 })
			},
			flags: [
				flag({
					code: 'TEE_PATTERN_FALLBACK',
					severity: 'warning',
					message: 'made-up',
					componentId: 'T1'
				})
			]
		});
		const row = branchTable(gravity, solved, SI_UNITS).rows[0]!;
		expect(row.cells.pattern).toBe('Diverging from branch');
		expect(cellLines(row.cells.kVelocity!)).toEqual(['Combined flow: 4.233']);
		expect(branchVelocityBasis(darby)).toBe('combined');
		expect(branchFallback('T1', solved.flags)).toBe(true);
		expect(anyBranchFallback(solved)).toBe(true);
		expect(anyBranchFallback(pumpTransferSolved({ branchResults: { T1: crane } }))).toBe(false);
		expect(branchVelocityBasis({ ...crane, lossModel: 'ideal' })).toBe('none');
	});
});

describe('valve flow direction', () => {
	it('states the sign of the flow in the column heading', () => {
		const columns = valveTable(project, pumpTransferSolved(), SI_UNITS).columns;
		expect(columns.find((c) => c.key === 'flow')?.label).toBe('Flow (+ inlet → outlet)');
	});
});

describe('SI quantities in API text', () => {
	it('shows them in display units, diameters in the diameter unit', () => {
		const text =
			'Crane (D_run = 0.1023 m, D_branch = 0.0779 m, angle 90°); 0.02 m³/s at 5 m, -52340.5 Pa';
		expect(siText(text, IMPERIAL_UNITS)).toBe(
			`Crane (D_run = ${sig4(0.1023 / IN)} in, D_branch = ${sig4(0.0779 / IN)} in, angle 90°); ${sig4(0.02 / GPM)} gpm at ${String(Number((5 / FT).toFixed(2)))} ft, ${sig4(-52340.5 / PSI)} psi`
		);
		expect(siText('Re = 2909, no units here', SI_UNITS)).toBe('Re = 2909, no units here');
	});

	it('keeps a quantity as quoted where its display value is not a finite number', () => {
		// An energy balance the API names where a head is near the largest double (apps/api
		// gga.balance_message, TSD §12 item 19): -1.79769e+308 m is -5.9e308 ft, which overflows.
		const text =
			'an EGL of -1.79769e+308 m at its start, and of 0 m at its end, with a head loss of ' +
			'1.7534e+304 m';
		expect(-1.79769e308 / FT).toBe(-Infinity);
		expect(String(Number((1.7534e304 / FT).toPrecision(4)))).toBe('5.753e+304');
		expect(siText(text, IMPERIAL_UNITS)).toBe(
			'an EGL of -1.79769e+308 m at its start, and of 0 ft at its end, with a head loss of ' +
				'5.753×10³⁰⁴ ft'
		);
		// In metres every one is finite, and shown as usual.
		expect(siText(text, SI_UNITS)).toBe(
			'an EGL of -1.798×10³⁰⁸ m at its start, and of 0 m at its end, with a head loss of ' +
				'1.753×10³⁰⁴ m'
		);
	});

	it('converts the units in a branch’s correlation text', () => {
		const solved = pumpTransferSolved({
			branchResults: {
				T1: {
					branchType: 'tee',
					lossModel: 'crane',
					pattern: 'diverging from run_inlet',
					combinedPortId: 'run_inlet',
					portFlows: { run_inlet: 0.03, run_outlet: -0.02, branch: -0.01 },
					kFactors: { run_outlet: 0.1, branch: 1.2 },
					pathHeadLosses: { run_outlet: 0.05, branch: 0.6 },
					referenceVelocity: 3,
					correlation: 'Made-up correlation (D_run = 0.1023 m)',
					inCorrelationRange: true
				}
			}
		});
		const row = branchTable(gravityBranchExample(), solved, SI_UNITS).rows[0]!;
		expect(cellLines(row.cells.correlation!)).toEqual(['Made-up correlation (D_run = 102.3 mm)']);
	});
});

describe("the convergence words' windows in display units (proposal solver-limits.md §3 D6a)", () => {
	// The API prints a falling window's first and last value, and the last's tolerance, so that the
	// first reads above the last and the last on its side of its tolerance (status._window). The
	// display units must keep that: a window that fell by less than a four-figure step, or a last
	// value just above its tolerance, must not read as no fall or as within it (the review of
	// slice D, D-web-2).
	type Prints = [string, string, string];
	const windows = windowPrints.windows as Prints[];
	/** Units to show: every flow unit and every length unit, and the US customary preset. */
	const shownIn: { prefs: UnitPreferences; symbol: 'm³/s' | 'm' }[] = [
		...CATEGORY_UNITS.flow.map((flow) => ({
			prefs: { ...SI_UNITS, flow },
			symbol: 'm³/s' as const
		})),
		...CATEGORY_UNITS.length.map((length) => ({
			prefs: { ...SI_UNITS, length },
			symbol: 'm' as const
		})),
		{ prefs: IMPERIAL_UNITS, symbol: 'm³/s' },
		{ prefs: IMPERIAL_UNITS, symbol: 'm' }
	];
	const category = (symbol: 'm³/s' | 'm') => (symbol === 'm' ? 'length' : 'flow');
	/** Significant figures of an API print (%g and repr write no trailing zero after a point). */
	const written = (print: string) =>
		print
			.split('e')[0]!
			.replace(/^-?0*\.?0*/, '')
			.replace('.', '').length;
	/** Significant figures of a shown number (its mantissa's, leading zeros aside). */
	const figures = (shown: string) =>
		shown
			.split(/e|×/)[0]!
			.replace(/^-?0*\.?0*/, '')
			.replace('.', '').length;

	it("keep each first value above its last, and each last on its side of its tolerance, as the API's", () => {
		expect(windows).toHaveLength(3000);
		const wrong: string[] = [];
		for (const { prefs, symbol } of shownIn) {
			for (const [first, last, tolerance] of windows) {
				const text = siText(
					`from ${first} ${symbol} to ${last} ${symbol} (${tolerance} ${symbol})`,
					prefs
				);
				const shown = shownQuantities(text);
				expect(shown).toHaveLength(3);
				const [f, l, t] = shown.map((q) => q.number) as Prints;
				const side = compareWritten(last, tolerance);
				const shownSide = compareWritten(l, t);
				if (compareWritten(f, l) <= 0 || (side > 0 ? shownSide <= 0 : shownSide > 0)) {
					wrong.push(`${prefs[category(symbol)]}: ${first}, ${last}, ${tolerance} -> ${text}`);
				}
			}
		}
		expect(wrong.slice(0, 5)).toEqual([]);
	}, 120_000);

	it('show at four figures each quantity that four figures tell apart from the others', () => {
		// Only quantities that four figures would show as another number the text writes take more
		// figures, so that every other quantity reads as before, and never more than 15, the
		// figures of the API's number a double holds after the conversion. Where 15 do not tell two
		// apart in the display unit, the text keeps the API's numbers and unit for that kind.
		let kept = 0;
		let longest = Infinity;
		for (const { prefs, symbol } of shownIn) {
			const f = new Formatter(prefs);
			for (const prints of windows) {
				const shown = shownQuantities(
					siText(prints.map((p) => `${p} ${symbol}`).join(', '), prefs)
				);
				const at = (print: string, k: number) => f.num(Number(print), category(symbol), k);
				/** Whether `print` reads apart at `k` figures from every other number written. */
				const apartAt = (print: string, k: number) =>
					prints.every(
						(other) =>
							compareWritten(other, print) === 0 || compareWritten(at(other, k), at(print, k)) !== 0
					);
				const upTo15 = [...Array(12).keys()].map((k) => 4 + k);
				if (prints.some((print) => !upTo15.some((k) => apartAt(print, k)))) {
					kept += 1;
					expect(shown).toEqual(prints.map((number) => ({ number, unit: symbol })));
					longest = Math.min(longest, Math.max(...prints.map(written)));
					continue;
				}
				prints.forEach((print, i) => {
					const shownHere = `${shown[i]!.number} ${shown[i]!.unit}`;
					if (apartAt(print, 4)) expect(shownHere).toBe(f.value(Number(print), category(symbol)));
					else {
						// The same value to more figures, at most 15, never another number.
						const more = upTo15.map((k) => f.value(Number(print), category(symbol), { digits: k }));
						expect(more).toContain(shownHere);
					}
				});
			}
		}
		// Only beside the API's prints of 15 figures or more, its own last resort (status._window).
		expect(kept).toBeGreaterThan(0);
		expect(longest).toBeGreaterThanOrEqual(15);
	}, 120_000);

	it("tell apart the windows of the API's tests in L/s and gpm, a three-figure value as before", () => {
		// The words as the API's status._converging_words printed them for the windows of
		// apps/api tests/unit/test_still_converging.py (D6a: the design's window, and a last value
		// beside its stop), after gga's header (the last change at three figures).
		const message = (first: string, last: string, stop: string) =>
			`not converged after 100 iterations (largest flow change 1.23e-05 m³/s, continuity ` +
			`residual 0 m³/s, energy residual 0 m); the solve was still converging when it reached ` +
			`Maximum iterations (100): its largest flow change fell in each of its last 10 iterations, ` +
			`from ${first} m³/s to ${last} m³/s, each time to 0.999991 or less of the one before; at ` +
			`that rate it would reach its stop tolerance (${stop} m³/s) in about 3 further iterations`;
		const design = message('1.2349e-05', '1.23478e-05', '1.23477e-05');
		const beside = message('1.2252e-05', '1.2251e-05', '1.2e-05');
		// L/s is 1e-3 m³/s: the API's figures, the decimal point moved (four as before for the
		// header, which four figures tell apart).
		expect(siText(design, SI_UNITS)).toContain(
			'(largest flow change 0.0123 L/s, continuity residual 0 L/s, energy residual 0 m)'
		);
		expect(siText(design, SI_UNITS)).toContain(
			'from 0.012349 L/s to 0.0123478 L/s, each time to 0.999991 or less of the one before; at ' +
				'that rate it would reach its stop tolerance (0.0123477 L/s)'
		);
		expect(siText(beside, SI_UNITS)).toContain(
			'from 0.012252 L/s to 0.012251 L/s, each time to 0.999991 or less of the one before; at ' +
				'that rate it would reach its stop tolerance (0.012 L/s)'
		);
		for (const [text, si] of [
			[design, [1.23e-5, 0, 1.2349e-5, 1.23478e-5, 1.23477e-5]],
			[beside, [1.23e-5, 0, 1.2252e-5, 1.2251e-5, 1.2e-5]]
		] as const) {
			const shown = shownQuantities(siText(text, IMPERIAL_UNITS)).filter((q) => q.unit === 'gpm');
			const [header, , first, last, stop] = shown.map((q) => q.number);
			expect(shown).toHaveLength(5);
			// Each is its value in gpm at the figures it shows; the header at four, as before.
			shown.forEach((q, i) =>
				si[i] === 0
					? expect(q.number).toBe('0')
					: expect(Number(q.number)).toBe(Number((si[i]! / GPM).toPrecision(figures(q.number))))
			);
			expect(header).toBe(sig4(1.23e-5 / GPM));
			expect(compareWritten(first!, last!)).toBe(1);
			expect(compareWritten(last!, stop!)).toBe(1);
		}
	});

	it("keeps the API's numbers where 15 figures in the display unit do not tell two apart", () => {
		// Two doubles a step apart, as the API prints a last value and its tolerance where no print
		// of 15 digits or fewer tells them apart (status._window's repr): 15 figures do not tell
		// them apart in any unit, so the flows keep the API's own numbers and unit; the energy
		// residuals, another kind, are shown in the display unit.
		const text =
			'from 2e-12 m³/s to 1.0614439672544569e-12 m³/s, at its stop tolerance ' +
			'(1.0614439672544567e-12 m³/s); its energy residual fell from 0.5 m to 0.25 m';
		expect((1.0614439672544569e-12).toPrecision(15)).toBe((1.0614439672544567e-12).toPrecision(15));
		expect(siText(text, SI_UNITS)).toBe(text);
		expect(siText(text, { ...SI_UNITS, flow: 'm3/s' })).toBe(text);
		expect(siText(text, IMPERIAL_UNITS)).toBe(
			text.replace('from 0.5 m to 0.25 m', `from ${sig4(0.5 / FT)} ft to ${sig4(0.25 / FT)} ft`)
		);
		// Two prints of 15 figures that 15 figures in gpm do not tell apart: 16 would, but the 16th
		// figure of a converted double is the conversion's rounding (9e-09 m³/s is
		// 9e-09 × 60 / (231 × 0.0254³) = 0.000142652908273400144… gpm, which the double nearest it
		// shows as 0.0001426529082734002 at 16), so they keep the API's numbers too.
		const close = 'from 9.00000000000002e-09 m³/s to 9e-09 m³/s';
		expect((9.00000000000002e-9 / GPM).toPrecision(15)).toBe((9e-9 / GPM).toPrecision(15));
		expect(siText(close, IMPERIAL_UNITS)).toBe(close);
	});
});

describe('assigned-flow nodes (SDD §4.11, PRD §3.2.1)', () => {
	const demand = assignedFlowProject(0.012);
	const solved = assignedFlowSolved();

	it('have a table of their own: the flow as entered, the static pressure, HGL and flags', () => {
		const table = assignedFlowTable(demand, solved, SI_UNITS, demand);
		expect(table.columns.map((c) => [c.key, c.label, c.unit])).toEqual([
			['direction', 'Direction', undefined],
			['flow', 'Assigned flow', 'L/s'],
			['elevation', 'Elevation', 'm'],
			['pressure', 'Pressure', 'kPa(g)'],
			['absolutePressure', 'Absolute pressure', 'kPa(a)'],
			['hgl', 'HGL', 'm']
		]);
		expect(table.rows).toHaveLength(1);
		const [row] = table.rows;
		expect([row!.name, row!.detail]).toEqual([
			'Process user',
			'Assigned flow (demand or supply) · AF1'
		]);
		expect(row!.cells).toEqual({
			direction: 'Demand',
			flow: '12',
			elevation: '2',
			pressure: '-99',
			absolutePressure: '2.325',
			hgl: '-8.1'
		});
		expect(row!.flags.map((f) => f.code)).toEqual(['BELOW_VAPOR_PRESSURE']);
	});

	it('show a supply by its direction and magnitude, in US units', () => {
		const supply = assignedFlowProject(-0.012);
		const row = assignedFlowTable(supply, solved, IMPERIAL_UNITS, supply).rows[0]!;
		expect(row.cells.direction).toBe('Supply');
		expect(row.cells.flow).toBe(sig4(0.012 / GPM));
		expect(row.cells.pressure).toBe(sig4(-99000 / PSI));
		expect(row.cells.hgl).toBe(String(Number((-8.1 / FT).toFixed(2))));
		expect(assignedFlowTable(supply, solved, IMPERIAL_UNITS, supply).columns[1]!.unit).toBe('gpm');
	});

	it('show the flow of the project as solved, not as edited since; none without it', () => {
		// The project shown was edited after the solve (made-up values): the flow is the solved one.
		const edited = assignedFlowProject(0.02);
		expect(assignedFlowTable(edited, solved, SI_UNITS, demand).rows[0]!.cells.flow).toBe('12');
		const unknown = assignedFlowTable(edited, solved, SI_UNITS, null).rows[0]!.cells;
		expect([unknown.direction, unknown.flow]).toEqual(['—', '—']);
		// A flow of 0 has no direction: the node is a closed end, as a plug.
		const zero = assignedFlowProject(0);
		expect(assignedFlowTable(zero, solved, SI_UNITS, zero).rows[0]!.cells).toMatchObject({
			direction: 'None (as a plug)',
			flow: '0'
		});
	});

	it('are not boundaries: the boundary table and the views keep them apart', () => {
		expect(boundaryTable(demand, solved, SI_UNITS).rows.map((r) => r.key)).toEqual(['R1']);
		expect(availableViews(solved)).toEqual([
			'summary',
			'nodes',
			'links',
			'boundaries',
			'assignedFlows',
			'methods'
		]);
		// Only reservoirs and reference nodes: no assigned-flow view.
		expect(availableViews(pumpTransferSolved())).not.toContain('assignedFlows');
		// Closed off or on an undetermined level, the node has no result and no row.
		const none = assignedFlowSolved({
			boundaryResults: { R1: solved.boundaryResults.R1! }
		});
		expect(assignedFlowTable(demand, none, SI_UNITS, demand).rows).toEqual([]);
		expect(availableViews(none)).not.toContain('assignedFlows');
	});

	it('collects the node’s rows for its trace', () => {
		const groups = rowsForElement(
			demand,
			solved,
			SI_UNITS,
			{ kind: 'component', id: 'AF1' },
			demand
		);
		expect(groups.map((g) => [g.title, g.rows.map((r) => r.detail)])).toEqual([
			['Assigned flow', ['Assigned flow (demand or supply) · AF1']],
			['Ports', ['Port 1']]
		]);
		expect(groups[0]!.rows[0]!.cells.flow).toBe('12');
	});
});

describe('elementSummary', () => {
	const solved = pumpTransferSolved();
	const summary = (element: ElementRef, from: SolvedState = solved) =>
		elementSummary(project, from, SI_UNITS, element);
	const shown = (element: ElementRef, from?: SolvedState) =>
		summary(element, from)?.items.map((i) => [i.label, i.unit ?? '', cellLines(i.cell).join('; ')]);

	it('shows the key values of each kind, as the results tables show them', () => {
		const pump = summary({ kind: 'component', id: 'P1' });
		const pumpRow = pumpTable(project, solved, SI_UNITS).rows[0]!;
		// A pump's NPSH reading is its ratio, as the table's default (pumps-nits.md item 4, Q3).
		expect(pump?.items.map((i) => i.key)).toEqual(['status', 'flow', 'head', 'npshMarginRatio']);
		expect(shown({ kind: 'component', id: 'P1' })?.at(-1)).toEqual(['NPSH margin ratio', '', '4']);
		for (const item of pump!.items) expect(item.cell).toEqual(pumpRow.cells[item.key]);
		expect(shown({ kind: 'connection', id: 'L3' })).toEqual([
			['Flow', 'L/s', '20'],
			['Velocity', 'm/s', '4'],
			['Head loss', 'm', '8']
		]);
		expect(summary({ kind: 'component', id: 'V1' })?.items.map((i) => i.key)).toEqual([
			'state',
			'flow',
			'pressureDrop'
		]);
		expect(summary({ kind: 'component', id: 'R1' })?.items.map((i) => i.key)).toEqual(['outflow']);
	});

	it('leaves out values the solve has none of, and has none for an element it did not solve', () => {
		const noVapor = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({
					npshAvailable: null,
					npshMargin: null,
					npshMarginRatio: null,
					suctionAbsolutePressure: null
				})
			}
		});
		expect(summary({ kind: 'component', id: 'P1' }, noVapor)?.items.map((i) => i.key)).toEqual([
			'status',
			'flow',
			'head'
		]);
		expect(summary({ kind: 'component', id: 'new' })).toBeNull();
		expect(summary({ kind: 'connection', id: 'L9' })).toBeNull();
	});

	it('names the cavitation and the margin of a pump with no ratio whose margin is negative, as its ratio cell does (pumps-nits.md item 4)', () => {
		// Made-up: NPSHr 0 at the operating flow, NPSHa −2.521 m, so the margin −2.521 m, no ratio
		// and CAVITATION raised (corpus unit_rich1090 PU2). Build's strip must not drop it as "—".
		const cavitating = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({
					npshAvailable: -2.521,
					npshRequired: 0,
					npshMargin: -2.521,
					npshMarginRatio: null
				})
			},
			flags: [flag({ code: 'CAVITATION', severity: 'invalid', message: 'x', componentId: 'P1' })]
		});
		const items = summary({ kind: 'component', id: 'P1' }, cavitating)!.items;
		const npsh = items.map((i) => `${i.label} ${cellLines(i.cell).join(' ')}`).join(' | ');
		expect(npsh).toMatch(/cavitat/i);
		expect(npsh).toMatch(/[-−]2\.521/);
		// A pump with NPSHr 0 and a positive margin has no ratio and is not said to cavitate.
		const zero = pumpTransferSolved({
			pumpResults: {
				P1: pumpResult({
					npshAvailable: 5,
					npshRequired: 0,
					npshMargin: 5,
					npshMarginRatio: null
				})
			}
		});
		const quiet = summary({ kind: 'component', id: 'P1' }, zero)!.items;
		expect(quiet.map((i) => cellLines(i.cell).join(' ')).join(' | ')).not.toMatch(/cavitat/i);
	});

	it('carries the flags about the element', () => {
		const flagged = pumpTransferSolved({
			flags: [
				flag({ code: 'CAVITATION', severity: 'invalid', message: 'Cavitating', componentId: 'P1' }),
				flag({
					code: 'TRANSITIONAL_FLOW',
					severity: 'warning',
					message: 'About L2',
					connectionId: 'L2'
				})
			]
		});
		expect(summary({ kind: 'component', id: 'P1' }, flagged)?.flags.map((f) => f.code)).toEqual([
			'CAVITATION'
		]);
		expect(summary({ kind: 'connection', id: 'L2' }, flagged)?.flags.map((f) => f.code)).toEqual([
			'TRANSITIONAL_FLOW'
		]);
		expect(summary({ kind: 'connection', id: 'L3' }, flagged)?.flags).toEqual([]);
	});
});

describe('sorting results tables', () => {
	const row = (name: string, cells: Record<string, Cell>, flags: Flag[] = []): Row => ({
		key: name,
		element: { kind: 'component', id: name },
		name,
		detail: '',
		cells,
		flags
	});

	it('reads back the numbers the tables display', () => {
		expect(displayedNumber('18.98')).toBe(18.98);
		expect(displayedNumber('-0.5')).toBe(-0.5);
		expect(displayedNumber('2.555×10⁻⁶')).toBeCloseTo(2.555e-6, 15);
		expect(displayedNumber('1.2×10¹¹')).toBe(1.2e11);
		expect(displayedNumber('Running')).toBeNull();
		// Every number formatResultNumber writes reads back as the number it shows.
		for (const value of [0.0001234, -42.5, 235600, 3.5e-9, 7.25e12, -1.5e-7]) {
			const text = formatResultNumber(value);
			expect(displayedNumber(text)).toBeCloseTo(Number(value.toPrecision(4)), 20);
		}
	});

	it('sorts by the values shown, ties and empty values in table order and last', () => {
		const rows = [
			row('a', { p: '12.5', s: 'Running' }),
			row('b', { p: '—', s: 'Off' }),
			row('c', { p: '-3', s: 'Running' }),
			row('d', { p: { text: '≈ 0', title: 'round-off' }, s: 'Closed' }),
			row('e', { p: '1.2×10⁻⁵', s: 'Off' }),
			row('f', { p: '12.5', s: 'Running' })
		];
		const names = (sort: TableSort | null) => sortRows(rows, sort).map((r) => r.name);
		expect(names({ key: 'p', direction: 'ascending' })).toEqual(['c', 'd', 'e', 'a', 'f', 'b']);
		expect(names({ key: 'p', direction: 'descending' })).toEqual(['a', 'f', 'e', 'd', 'c', 'b']);
		expect(names({ key: 's', direction: 'ascending' })).toEqual(['d', 'b', 'e', 'a', 'c', 'f']);
		expect(names({ key: NAME_SORT_KEY, direction: 'descending' })).toEqual([
			'f',
			'e',
			'd',
			'c',
			'b',
			'a'
		]);
		expect(names(null)).toEqual(['a', 'b', 'c', 'd', 'e', 'f']);
	});

	it('sorts a value with a note after it by its value: the group table’s shutoff head at maximum speed (S6 review TBL-3)', () => {
		expect(sortValue('73.7 (79.74 at maximum speed)')).toBe(73.7);
		expect(sortValue('-2.5 (a note)')).toBe(-2.5);
		// Words, or a number inside words, stay text.
		expect(sortValue('Running at maximum speed (holding flow setpoint)')).toBe(
			'Running at maximum speed (holding flow setpoint)'
		);
		expect(sortValue('12 L/s: held')).toBe('12 L/s: held');
		const rows = [
			row('controlled', { s: '73.7 (79.74 at maximum speed)' }),
			row('fixed', { s: '73.68' }),
			row('none', { s: '—' })
		];
		const names = (direction: TableSort['direction']) =>
			sortRows(rows, { key: 's', direction }).map((r) => r.name);
		expect(names('ascending')).toEqual(['fixed', 'controlled', 'none']);
		expect(names('descending')).toEqual(['controlled', 'fixed', 'none']);
	});

	it('sorts a cell of several values by its largest, and knows which columns can sort', () => {
		const rows = [
			row('one', {
				v: [
					{ label: 'Pipe 1', value: '2' },
					{ label: 'Pipe 2', value: '5.5' }
				],
				x: '—'
			}),
			row('two', { v: '3', x: '—' })
		];
		expect(sortRows(rows, { key: 'v', direction: 'descending' }).map((r) => r.name)).toEqual([
			'one',
			'two'
		]);
		expect(sortableColumn(rows, 'v')).toBe(true);
		expect(sortableColumn(rows, 'x')).toBe(false);
		expect(sortableColumn(rows, NAME_SORT_KEY)).toBe(true);
	});

	// Review S1-R3 (proposals/open-defects.md §7): the extremes rank only the column they sort, so
	// each is checked against the whole table it names the first row of, sorted as the Summary's
	// link sorts it, in every unit the tables offer, over seeded random networks with exact ties,
	// values shown alike, flows against the drawn direction, connections of several pipes, and
	// results of no element in the project.
	it('finds the first rows of the Nodes and Links tables sorted by pressure and velocity, in every unit', () => {
		const random = mulberry32(20261125);
		const wide = widenedTransfer(20);
		for (let n = 0; n < 200; n++) {
			const solved = randomExtremes(random, wide);
			const lowest = lowestPressureNode(solved, wide);
			const highest = highestPressureNode(solved, wide);
			const fastest = fastestLink(solved, wide)?.id;
			for (const pressure of CATEGORY_UNITS.pressure) {
				for (const velocity of CATEGORY_UNITS.velocity) {
					const prefs = { ...SI_UNITS, pressure, velocity };
					const nodes = nodeTable(wide, solved, prefs).rows;
					const at = `network ${n}, ${pressure}, ${velocity}`;
					expect(lowest && `${lowest.componentId}:${lowest.portId}`, at).toBe(
						sortRows(nodes, { key: 'pressure', direction: 'ascending' })[0]?.key
					);
					expect(highest && `${highest.componentId}:${highest.portId}`, at).toBe(
						sortRows(nodes, { key: 'pressure', direction: 'descending' })[0]?.key
					);
					expect(fastest, at).toBe(
						sortRows(linkTable(wide, solved, prefs).rows, {
							key: 'velocity',
							direction: 'descending'
						})[0]?.key
					);
				}
			}
		}
	});

	// Review S1-R2: building the whole Nodes and Links tables made the Summary's extremes about 20
	// times slower on a network of 999 components, and Compare's once per case column.
	it('formats one pressure per port to find the extremes, and nothing for the highest velocity', () => {
		const solved = pumpTransferSolved();
		const ports = Object.keys(solved.nodeResults).length;
		const spies = (['num', 'diff', 'plain', 'value', 'column'] as const).map((m) =>
			vi.spyOn(Formatter.prototype, m)
		);
		const calls = () => spies.map((spy) => spy.mock.calls.length);
		try {
			lowestPressureNode(solved, project);
			expect(calls()).toEqual([ports, 0, 0, 0, 0]);
			expect(spies[0]!.mock.calls.every(([, category]) => category === 'pressure')).toBe(true);
			highestPressureNode(solved, project);
			expect(calls()).toEqual([2 * ports, 0, 0, 0, 0]);
			fastestLink(solved, project);
			expect(calls()).toEqual([2 * ports, 0, 0, 0, 0]);
		} finally {
			for (const spy of spies) spy.mockRestore();
		}
	});

	// The Summary's NPSH extreme is the margin ratio since the owner's nit 4 and Q3 (2026-11-12,
	// "Ratio everywhere"; docs/proposals/pumps-nits.md item 4): this test moved from
	// smallestNpshMargin to it, at the same strictness.
	it('finds the highest pressure and the smallest NPSH margin ratio', () => {
		const solved = pumpTransferSolved();
		const highest = highestPressureNode(solved, project);
		expect(highest?.pressure).toBe(
			Math.max(...Object.values(solved.nodeResults).map((n) => n.pressure))
		);
		expect(smallestNpshMarginRatio(solved, project)).toEqual({ id: 'P1', ratio: 4 });
		expect(
			smallestNpshMarginRatio(
				pumpTransferSolved({ pumpResults: { P1: pumpResult({ npshMarginRatio: null }) } }),
				project
			)
		).toBeNull();
	});
});

// proposals/open-defects.md S1. The owner (2026-11-25): "Use absolute value of velocity": the
// Velocity column ranks by speed |v|, a connection of several pipes by its largest, its cells still
// signed; a tie of the text shown breaks by the value the API returned; and each of the Summary's
// extremes is the first row of the table its link sorts (the pattern of pumps-nits.md §11, L2).
describe('the Summary’s extremes are the first rows of the tables their links sort (proposals/open-defects.md S1)', () => {
	const { nodeResults, linkResults } = pumpTransferSolved();
	/** Made-up values: a connection of one pipe at `velocity`, its flow signed alike. */
	const pipeAt = (velocity: number) =>
		link({
			flow: velocity / 200,
			velocity,
			segments: [{ ...link().segments[0]!, velocity }]
		});
	const first = (table: Table, key: string, direction: TableSort['direction']) =>
		sortRows(table.rows, { key, direction })[0]?.key;
	const cellOf = (table: Table, key: string, column: string) =>
		table.rows.find((r) => r.key === key)!.cells[column];

	for (const [units, prefs] of [
		['SI', SI_UNITS],
		['US', IMPERIAL_UNITS]
	] as const) {
		/** A velocity as the table shows it in these units (1 ft = 0.3048 m). */
		const shown = (v: number) => sig4(prefs === SI_UNITS ? v : v / FT);

		it(`names the lower of two pressures shown alike, and Nodes sorted lowest first puts it first (${units} units)`, () => {
			// Made-up results: 19601 Pa at the pump's suction, 19600 Pa at the discharge tank, before
			// it in the API's order but after it in the table's: 19.6 kPa(g) and 2.843 psig each.
			expect([sig4(19601 / 1000), sig4(19600 / 1000)]).toEqual(['19.6', '19.6']);
			expect([sig4(19601 / PSI), sig4(19600 / PSI)]).toEqual(['2.843', '2.843']);
			const solved = pumpTransferSolved({
				nodeResults: {
					...nodeResults,
					'P1:suction': node('P1', 'suction', {
						pressure: 19601,
						absolutePressure: 19601 + 101325,
						velocity: 2
					})
				}
			});
			const table = nodeTable(project, solved, prefs);
			expect(cellOf(table, 'P1:suction', 'pressure')).toBe(cellOf(table, 'R2:port_1', 'pressure'));
			const lowest = lowestPressureNode(solved, project);
			expect(lowest).toBe(solved.nodeResults['R2:port_1']);
			expect(first(table, 'pressure', 'ascending')).toBe('R2:port_1');
		});

		it(`names the higher of two pressures shown alike, and Nodes sorted highest first puts it first (${units} units)`, () => {
			// Made-up results: 100000 Pa at the pump's discharge, 100004 Pa at the valve's inlet after
			// it: 100 kPa(g) and 14.5 psig each.
			expect([sig4(100000 / 1000), sig4(100004 / 1000)]).toEqual(['100', '100']);
			expect([sig4(100000 / PSI), sig4(100004 / PSI)]).toEqual(['14.5', '14.5']);
			const solved = pumpTransferSolved({
				nodeResults: {
					...nodeResults,
					'V1:inlet': node('V1', 'inlet', {
						pressure: 100004,
						absolutePressure: 100004 + 101325,
						velocity: 4
					})
				}
			});
			const table = nodeTable(project, solved, prefs);
			expect(cellOf(table, 'P1:discharge', 'pressure')).toBe(cellOf(table, 'V1:inlet', 'pressure'));
			expect(highestPressureNode(solved, project)).toBe(solved.nodeResults['V1:inlet']);
			expect(first(table, 'pressure', 'descending')).toBe('V1:inlet');
		});

		it(`names the faster of two velocities shown alike, and Links sorted highest first puts it first (${units} units)`, () => {
			// Made-up results: 4 m/s in L2, 4.0004 m/s in L3 after it: 4 m/s and 13.12 ft/s each.
			expect([sig4(4), sig4(4.0004)]).toEqual(['4', '4']);
			expect([sig4(4 / FT), sig4(4.0004 / FT)]).toEqual(['13.12', '13.12']);
			const solved = pumpTransferSolved({
				linkResults: { ...linkResults, L2: pipeAt(4), L3: pipeAt(4.0004) }
			});
			const table = linkTable(project, solved, prefs);
			expect(cellOf(table, 'L2', 'velocity')).toBe(cellOf(table, 'L3', 'velocity'));
			expect(fastestLink(solved, project)).toEqual({ id: 'L3', velocity: 4.0004 });
			expect(first(table, 'velocity', 'descending')).toBe('L3');
		});

		it(`ranks a connection whose flow runs against its drawn direction by its speed, its cell still signed (${units} units)`, () => {
			// Made-up results: L1's flow from the pump to the suction tank at 4.893 m/s, the fastest;
			// L2 4.378 m/s, L3 2 m/s.
			const solved = pumpTransferSolved({
				linkResults: { L1: pipeAt(-4.893), L2: pipeAt(4.378), L3: pipeAt(2) }
			});
			const table = linkTable(project, solved, prefs);
			expect(cellOf(table, 'L1', 'velocity')).toBe(shown(-4.893));
			expect(fastestLink(solved, project)).toEqual({ id: 'L1', velocity: 4.893 });
			const order = (direction: TableSort['direction']) =>
				sortRows(table.rows, { key: 'velocity', direction }).map((r) => r.key);
			expect(order('descending')).toEqual(['L1', 'L2', 'L3']);
			expect(order('ascending')).toEqual(['L3', 'L2', 'L1']);
		});

		it(`ranks a connection of several pipes by its largest speed, each pipe's cell signed like its flow (${units} units)`, () => {
			// Made-up results: L1 a 102.3 mm pipe then a 52.5 mm pipe, its flow against its drawn
			// direction (−2.1 and −4.893 m/s; series pipes carry one flow, so one sign), L2 4.378 m/s.
			const [pipe] = link().segments;
			const solved = pumpTransferSolved({
				linkResults: {
					L1: link({
						flow: -0.0402,
						velocity: -2.1,
						segments: [
							{ ...pipe!, index: 0, velocity: -2.1 },
							{ ...pipe!, index: 1, velocity: -4.893 }
						]
					}),
					L2: pipeAt(4.378),
					L3: pipeAt(2)
				}
			});
			const table = linkTable(project, solved, prefs);
			expect(cellLines(cellOf(table, 'L1', 'velocity')!)).toEqual([
				`Pipe 1: ${shown(-2.1)}`,
				`Pipe 2: ${shown(-4.893)}`
			]);
			expect(fastestLink(solved, project)).toEqual({ id: 'L1', velocity: 4.893 });
			expect(first(table, 'velocity', 'descending')).toBe('L1');
		});
	}

	it('names, of pressures exactly equal, the port the Nodes table lists first, whatever order the API gave', () => {
		// Made-up results: the discharge tank first in the API's order, at the pump suction's
		// pressure exactly; the table lists the pump before the tank (project order).
		const { 'R2:port_1': tank, ...rest } = nodeResults;
		const solved = pumpTransferSolved({
			nodeResults: {
				'R2:port_1': tank!,
				...rest,
				'P1:suction': node('P1', 'suction', {
					pressure: tank!.pressure,
					absolutePressure: tank!.absolutePressure,
					velocity: 2
				})
			}
		});
		const table = nodeTable(project, solved, SI_UNITS);
		expect(first(table, 'pressure', 'ascending')).toBe('P1:suction');
		expect(lowestPressureNode(solved, project)).toBe(solved.nodeResults['P1:suction']);
	});

	it('names, of speeds exactly equal, the connection the Links table lists first, whatever order the API gave', () => {
		// Made-up results: L3 before L2 in the API's order, both at 4 m/s.
		const solved = pumpTransferSolved({
			linkResults: { L3: pipeAt(4), L1: pipeAt(2), L2: pipeAt(-4) }
		});
		const table = linkTable(project, solved, SI_UNITS);
		expect(first(table, 'velocity', 'descending')).toBe('L2');
		expect(fastestLink(solved, project)).toEqual({ id: 'L2', velocity: 4 });
	});
});

describe('rowsForElement builds only the element’s rows', () => {
	/** rowsForElement's definition: the whole tables, each element's rows filtered from them. */
	function reference(
		project: Project,
		solved: SolvedState,
		element: ElementRef,
		inputs: Project | null
	) {
		const tables =
			element.kind === 'connection'
				? [['Pipe connection', linkTable(project, solved, SI_UNITS)] as const]
				: ([
						['Pump', pumpTable(project, solved, SI_UNITS)],
						['Valve', valveTable(project, solved, SI_UNITS)],
						['Relief valve', reliefTable(project, solved, SI_UNITS, inputs)],
						['Equipment', equipmentTable(project, solved, SI_UNITS)],
						['Orifice plate', orificeTable(project, solved, SI_UNITS)],
						['Branch', branchTable(project, solved, SI_UNITS)],
						['Boundary', boundaryTable(project, solved, SI_UNITS)],
						['Assigned flow', assignedFlowTable(project, solved, SI_UNITS, inputs)],
						['Ports', nodeTable(project, solved, SI_UNITS)]
					] as const);
		return tables
			.map(([title, table]) => ({
				title,
				columns: table.columns,
				rows: table.rows.filter(
					(r) => r.element.kind === element.kind && r.element.id === element.id
				)
			}))
			.filter((t) => t.rows.length > 0);
	}

	it('gives every element of every case of the export fixture the whole tables’ rows', () => {
		let checked = 0;
		for (const name of FIXTURE_NAMES) {
			for (const c of fixtureInput(name).cases) {
				const solved = c.response?.solvedState;
				const project = c.sent;
				if (!solved?.converged || !project) continue;
				const elements: ElementRef[] = [
					...project.components.map((x) => ({ kind: 'component' as const, id: x.id })),
					...project.connections.map((x) => ({ kind: 'connection' as const, id: x.id })),
					{ kind: 'component', id: 'GONE' }
				];
				for (const element of elements) {
					const groups = rowsForElement(project, solved, SI_UNITS, element, c.inputs);
					expect(
						groups.map((g) => ({ title: g.title, columns: g.table.columns, rows: g.rows }))
					).toEqual(reference(project, solved, element, c.inputs));
					for (const g of groups) expect(g.table.rows).toEqual(g.rows);
					checked++;
				}
			}
		}
		expect(checked).toBeGreaterThan(100);
	});
});

/** A seeded generator (mulberry32, as pump-lineups.test.ts): the same networks every run. */
function mulberry32(seed: number): () => number {
	let a = seed;
	return () => {
		a = (a + 0x6d2b79f5) | 0;
		let t = Math.imul(a ^ (a >>> 15), 1 | a);
		t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}

/**
 * The transfer example and `more` valves after it, each joined to the discharge tank by a
 * connection of its own (made-up: only the order of the ports and connections matters here).
 */
function widenedTransfer(more: number): Project {
	const p = structuredClone(pumpTransferExample());
	const valve = p.components.find((c) => c.id === 'V1')!;
	const pipe = p.connections.find((c) => c.id === 'L3')!;
	for (let i = 2; i <= more + 1; i++) {
		p.components.push({ ...structuredClone(valve), id: `V${i}`, name: `Valve ${i}` });
		p.connections.push({ ...structuredClone(pipe), id: `L${i + 2}`, fromComponentId: `V${i}` });
	}
	return p;
}

/**
 * Made-up results for `p`, in a shuffled order, with two ports and a connection of no element in
 * it: pressures and speeds at one random scale (10⁻⁵ to 10⁸), a quarter of them exactly equal to
 * an earlier one and a quarter within a part in 10⁶ of one (shown alike to 4 figures); each
 * connection's flow either way, through one to three pipes.
 */
function randomExtremes(random: () => number, p: Project): SolvedState {
	const pick = <T>(list: readonly T[]) => list[Math.floor(random() * list.length)]!;
	const drawn = (scale: number, seen: number[]) => {
		const r = random();
		const value =
			seen.length && r < 0.25
				? pick(seen)
				: seen.length && r < 0.5
					? pick(seen) * (1 + (random() - 0.5) * 1e-6)
					: random() * scale;
		seen.push(value);
		return value;
	};
	const shuffled = <T>(list: T[]) => {
		for (let i = list.length - 1; i > 0; i--) {
			const j = Math.floor(random() * (i + 1));
			[list[i], list[j]] = [list[j]!, list[i]!];
		}
		return list;
	};
	const scale = 10 ** Math.floor(random() * 14 - 5);
	const pressures: number[] = [];
	const ports = [
		...p.components.flatMap((c) => c.ports.map((port) => [c.id, port.id] as const)),
		['X1', 'port_1'] as const,
		['X2', 'port_1'] as const
	];
	const nodeResults = Object.fromEntries(
		shuffled(ports).map(([componentId, portId]) => {
			const pressure = drawn(scale, pressures) - scale / 2;
			return [
				`${componentId}:${portId}`,
				node(componentId, portId, { pressure, absolutePressure: pressure + 101325 })
			];
		})
	);
	const speeds: number[] = [];
	const linkResults = Object.fromEntries(
		shuffled([...p.connections.map((c) => c.id), 'L99']).map((id) => {
			const sign = random() < 0.5 ? -1 : 1;
			const pipes = Array.from({ length: 1 + Math.floor(random() * 3) }, (_, index) => ({
				...link().segments[0]!,
				index,
				velocity: sign * drawn(scale, speeds)
			}));
			const velocity = pipes[0]!.velocity;
			return [id, link({ flow: velocity / 200, velocity, segments: pipes })];
		})
	);
	return pumpTransferSolved({ nodeResults, linkResults });
}
