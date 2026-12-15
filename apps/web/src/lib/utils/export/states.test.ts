/**
 * What a file holds for each state of a case (proposal export.md §2.4, §7.1 items 4–9, 11 and 14),
 * with the real ProjectStore and Workspace (testing/workspace.ts) and a fake solver that answers
 * with the made-up states of testing/results.ts: the snapshot (exportInput) then the model
 * (buildExport). Values follow Compare's rule and `hasValues` and `stale`, never the status alone.
 * Also the times a file carries: its name the dialog's, the rest the press's (§12 item 36).
 */
import { afterEach, describe, expect, it } from 'vitest';
import { TopologyError, NetworkError, NotAStationError } from '../../api/client';
import type {
	Project,
	PumpGroupCurveResponse,
	SolvedState,
	SolveResponse,
	TopologyIssue
} from '../../api/types';
import { sourceLinks } from '../../components/links';
import {
	flag,
	link,
	pumpResult,
	pumpTransferSolved,
	response,
	systemCurveResponse
} from '../../testing/results';
import { testWorkspace } from '../../testing/workspace';
import type { Workspace } from '../../state/workspace.svelte';
import { compareCells, QUANTITIES, type CompareColumn } from '../compare';
import { decodeProject, fragmentOf, projectUrl } from '../encoding';
import { reversePiping } from '../edit';
import { pumpTransferExample } from '../examples';
import { addPipe } from '../piping';
import { pumpChartData } from '../pump-chart';
import { refusalWords, wordsText } from '../pump-groups';
import groupFixture from '../__fixtures__/pump-groups-input.json';
import { fastestLink, Formatter, lowestPressureNode } from '../results';
import { withScenarios } from '../scenarios';
import { displayUnit, fromSI, IMPERIAL_UNITS, SI_UNITS } from '../units';
import { writeCsvZip } from './csv';
import { fixtureInput, readSheet, sheetIds } from './export-testing.testing';
import { exportInput, nameStamp, type PageFacts } from './input';
import { buildExport, type ExportBundle, type ExportOptions } from './model';
import { writeXlsx } from './xlsx';
import { blobBytes, entryText, readZip } from './zip-reader.testing';

const NOW = new Date('2026-10-25T12:32:05Z');
const PAGE: PageFacts = {
	appVersion: 'feedfacefeedfacefeedfacefeedfacefeedface',
	serverSource: 'https://api.example.test/source',
	origin: 'https://opensolve-pipe.app'
};
const SHOWN: ExportOptions = { cases: 'shown', format: 'xlsx', units: 'display', link: true };
const ALL: ExportOptions = { ...SHOWN, cases: 'all' };

type Answer = (scenarioId: string | null, project: Project) => SolveResponse | Error;

/** A workspace whose solver answers with `answer` (a response, or an error to throw). */
function workspace(project: Project, answer: Answer): Workspace {
	return testWorkspace(project, {
		solver: {
			solve: async (p, _o, request) => {
				const a = answer(request?.scenarioId ?? null, p);
				if (a instanceof Error) throw a;
				return a;
			}
		}
	});
}

const converged = (values: Partial<SolvedState> = {}) => response(pumpTransferSolved(values));
const notConverged = () =>
	response(
		pumpTransferSolved({
			converged: false,
			flags: [flag({ code: 'NOT_CONVERGED', severity: 'invalid', message: 'did not converge' })]
		})
	);

const twoScenarios = () =>
	withScenarios(pumpTransferExample(), [
		{
			id: 'S1',
			name: 'Winter',
			overrides: [{ kind: 'component', componentId: 'R2', field: 'liquidLevel', value: 4 }]
		},
		{
			id: 'S2',
			name: 'Peak',
			overrides: [{ kind: 'component', componentId: 'P1', field: 'speed', value: 0.9 }]
		}
	]);

const bundleOf = (ws: Workspace, options: ExportOptions = SHOWN): ExportBundle =>
	buildExport(exportInput(ws, options, NOW, PAGE));

/** A hydraulic edit: the length of L3's pipe (results go out of date). */
function lengthen(ws: Workspace): void {
	const result = ws.store.update((d) => {
		d.connections.find((c) => c.id === 'L3')!.piping.pipes[0]!.length += 1;
	}, 'lengthen');
	expect(result.ok).toBe(true);
}

const ELEMENT_SHEETS = [
	'nodes',
	'links',
	'pipes',
	'fittings',
	'pumps',
	'pump-curves',
	'valves',
	'boundaries'
];

describe('a solve that did not converge (item 4)', () => {
	it('gives About, Flags and Methods only, saying so, and "(not converged)"', async () => {
		const ws = workspace(pumpTransferExample(), () => notConverged());
		await ws.store.solve();
		expect(ws.store.caseStatus(null)).toBe('not_converged');
		const bundle = bundleOf(ws);
		expect(sheetIds(bundle)).toEqual(['about', 'flags', 'methods']);
		for (const id of ['flags', 'methods']) {
			expect(bundle.sheets.find((s) => s.id === id)!.caption).toContain(
				' — DID NOT CONVERGE: not a solution'
			);
		}
		expect(readSheet(bundle, 'flags').column('Results')).toEqual(['Did not converge']);
		expect(bundle.fileName).toMatch(/ \(not converged\)\.xlsx$/);
		expect(bundle.warnings.map((w) => w.kind)).toEqual(['not_converged']);
		const about = readSheet(bundle, 'about');
		expect(about.rows.find((r) => r[1] === 'Values in this file')?.[2]).toMatch(
			/^No: the solve did not converge/
		);
	});

	/** A solve that did not converge with `message` and the report's list `named` (test inputs). */
	const namedBy = (message: string, named: string[]) =>
		workspace(pumpTransferExample(), () =>
			response(
				pumpTransferSolved({
					converged: false,
					convergence: {
						innerIterations: 100,
						outerIterations: 30,
						message,
						oscillatingComponents: named,
						maxContinuityResidual: { value: 0.001, elementId: 'P1:suction' },
						maxEnergyResidual: { value: 0.02, elementId: 'L3' }
					},
					flags: [flag({ code: 'NOT_CONVERGED', severity: 'invalid', message: 'did not converge' })]
				})
			)
		);
	/** About's row of what the convergence message names, and that no other label holds it. */
	async function namedRow(ws: Workspace): Promise<unknown> {
		await ws.store.solve();
		const about = readSheet(bundleOf(ws), 'about');
		for (const old of ['Oscillating components', 'Components named in the convergence message']) {
			expect(about.rows.some((r) => r[1] === old)).toBe(false);
		}
		return about.rows.find(
			(r) => r[1] === 'Components and connections named in the convergence message'
		)?.[2];
	}

	it("names the convergence report's components as named in its message, not as oscillating", async () => {
		// The report's list is what the message names as the cause, at every exit (over-control,
		// assigned flows it cannot pass, fallbacks returned from, a status cycle), so About gives
		// it under that name (proposals/solver-limits.md §3 D1); this message names them unquoted.
		const cycle = 'statuses oscillate between states already solved (components: P1, V1)';
		expect(await namedRow(namedBy(cycle, ['V1', 'P1']))).toBe('V1; P1');
	});

	it('lists the components the message quotes where the report lists none', async () => {
		// A part no reservoir reaches, closed off by a valve's status rule: the message quotes
		// them and the report's list is empty (apps/api test_system_curve_reasons.py's
		// assigned-flow node and check valve, with this project's ids). The row is what the
		// convergence card links (flag-text.ts convergenceNamedIds), never "None" beside them.
		const closedOff =
			"no reservoir or reference node reaches 'P1' through open elements, so no steady state " +
			"carries that flow; closed around it: check valve 'V1' (closed by its status rule)";
		expect(await namedRow(namedBy(closedOff, []))).toBe('P1; V1');
		expect(await namedRow(namedBy('the iteration diverged', []))).toBe('None');
	});

	it('lists the ids the message quotes, then the report’s others, each once', async () => {
		// Over-control: the message quotes a valve, a port of the pump and a pipe connection, and
		// names the report's list unquoted; V1 is in both (test inputs).
		const overControl =
			"over-controlled: valve 'V1' and 'P1:discharge' hold 'L3' (control valves: V1, R2)";
		expect(await namedRow(namedBy(overControl, ['V1', 'R2']))).toBe('V1; P1; L3; R2');
	});

	it('the same when it is out of date too (caseStatus says "stale")', async () => {
		const ws = workspace(twoScenarios(), (id) => (id === null ? notConverged() : converged()));
		await ws.store.solveAll();
		lengthen(ws);
		expect(ws.store.caseStatus(null)).toBe('stale');
		const shown = bundleOf(ws);
		expect(sheetIds(shown)).toEqual(['about', 'flags', 'methods']);
		expect(shown.warnings[0]).toEqual({
			kind: 'not_converged',
			text: expect.stringContaining('This out-of-date solve did not converge')
		});
		expect(shown.fileName).toMatch(
			/^Pump transfer between two tanks - Base case - results .* \(not converged\)\.xlsx$/
		);
		expect(readSheet(shown, 'flags').column('Results')).toEqual(['Did not converge, out of date']);
		const all = bundleOf(ws, ALL);
		const compare = readSheet(all, 'compare-cases');
		expect(compare.get(compare.rows[0]!, 'Base case')).toBe('Out of date; Did not converge');
		expect(readSheet(all, 'nodes').column('Case id').includes(null)).toBe(false);
	});
});

describe('out-of-date results (item 5)', () => {
	it('are labelled in About, every caption, every row and Compare, and link the project as solved', async () => {
		const ws = workspace(twoScenarios(), () => converged());
		await ws.store.solveAll();
		const sent = ws.store.sentProjectFor(null)!;
		lengthen(ws);
		const bundle = bundleOf(ws);
		for (const sheet of bundle.sheets) {
			expect(sheet.caption).toContain(' — OUT OF DATE: the project changed after this solve');
		}
		for (const id of ELEMENT_SHEETS) {
			expect(new Set(readSheet(bundle, id).column('Results'))).toEqual(new Set(['Out of date']));
		}
		const about = readSheet(bundle, 'about');
		const row = (item: string) => about.rows.find((r) => r[1] === item)?.[2];
		expect(row('Out of date')).toContain(
			'Results out of date: the project changed after this solve.'
		);
		const asSolved = projectUrl({ ...sent, methodVersion: '1.0.0' }, PAGE.origin);
		expect(row('Link 1')).toBe(asSolved);
		expect(row('Link 1 is')).toBe('the project as solved, before the later changes');
		expect(bundle.warnings.map((w) => w.kind)).toEqual(['stale']);
		const compare = readSheet(bundleOf(ws, ALL), 'compare-cases');
		expect(compare.rows[0]!.slice(5).filter((c) => c !== null)).toEqual([
			'Out of date; Converged, 0 physically invalid',
			'Out of date; Converged, 0 physically invalid',
			'Out of date; Converged, 0 physically invalid'
		]);
	});
});

describe('names and structure (item 6)', () => {
	it('a current case takes the current names', async () => {
		const ws = workspace(pumpTransferExample(), () => converged());
		await ws.store.solve();
		ws.store.update((d) => {
			d.components.find((c) => c.id === 'V1')!.name = 'Renamed valve';
		}, 'rename');
		expect(ws.store.results.stale).toBe(false);
		const bundle = bundleOf(ws);
		expect(readSheet(bundle, 'valves').column('Valve')).toEqual(['Renamed valve']);
		expect(readSheet(bundle, 'links').column('Connection')).toContain(
			'Transfer pump → Renamed valve'
		);
	});

	it('an out-of-date case keeps its connection ends, flow sign and names as solved', async () => {
		const ws = workspace(pumpTransferExample(), () => converged());
		await ws.store.solve();
		const reversed = ws.store.update((d) => {
			const c = d.connections.find((x) => x.id === 'L3')!;
			[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
			[c.fromPortId, c.toPortId] = [c.toPortId, c.fromPortId];
		}, 'reverse');
		expect(reversed.ok).toBe(true);
		expect(ws.store.results.stale).toBe(true);
		const t = readSheet(bundleOf(ws), 'links');
		const l3 = t.rows.find((r) => t.get(r, 'Connection id') === 'L3')!;
		expect(t.get(l3, 'Connection')).toBe('Discharge isolation valve → Discharge tank');
		expect(t.get(l3, 'From id')).toBe('V1');
		expect(t.get(l3, 'Flow (+ from → to)')).toBe(fromSI(0.02, 'L/s'));
	});

	it('an out-of-date row keeps the solved element’s name and type when its id is re-used', async () => {
		const ws = workspace(pumpTransferExample(), () => converged());
		await ws.store.solve();
		expect(ws.remove('V1', true)).toBe(true);
		const joined = ws.project.connections.find((c) => c.fromComponentId === 'P1')!;
		expect(ws.insert(joined.id, 'prv')).toBe('V1');
		expect(ws.project.components.find((c) => c.id === 'V1')).toMatchObject({ valveType: 'prv' });
		const t = readSheet(bundleOf(ws), 'valves');
		expect(t.column('Valve')).toEqual(['Discharge isolation valve']);
		expect(t.column('Type')).toEqual(['Gate']);
	});
});

describe('cases (item 7)', () => {
	it('Case id and Case columns appear exactly with scenarios; Solved at and Results always', async () => {
		const plain = workspace(pumpTransferExample(), () => converged());
		await plain.store.solve();
		const scenarios = workspace(twoScenarios(), () => converged());
		await scenarios.store.solve();
		for (const sheet of bundleOf(plain).sheets.filter((s) => s.kind === 'table')) {
			const labels = sheet.columns.map((c) => c.label);
			expect(labels.slice(0, 2)).toEqual(['Solved at', 'Results']);
			expect(labels).not.toContain('Case id');
		}
		for (const sheet of bundleOf(scenarios).sheets.filter((s) => s.kind === 'table')) {
			expect(sheet.columns.slice(0, 4).map((c) => c.label)).toEqual([
				'Case id',
				'Case',
				'Solved at',
				'Results'
			]);
		}
	});

	it('All cases stacks the rows in case order, with Compare cases and no Trace', async () => {
		const ws = workspace(twoScenarios(), () => converged());
		await ws.store.solveAll();
		const bundle = bundleOf(ws, ALL);
		const ids = sheetIds(bundle);
		expect(ids).toContain('compare-cases');
		expect(ids).not.toContain('trace');
		const nodes = readSheet(bundle, 'nodes');
		const cases = nodes.column('Case id');
		expect(cases).toEqual([...Array(6).fill(null), ...Array(6).fill('S1'), ...Array(6).fill('S2')]);
		expect(nodes.column('Case').slice(6, 7)).toEqual(['Winter']);
		expect(bundle.fileName).toMatch(/^Pump transfer between two tanks - All cases - results /);
		expect(bundle.omitted.map((o) => o.what)).toContain('Trace');
	});

	it('marks exactly the out-of-date case and the one that did not converge', async () => {
		const ws = workspace(twoScenarios(), (id) => (id === 'S1' ? notConverged() : converged()));
		await ws.store.solveAll();
		// A change to S2's own value: only S2 goes out of date.
		ws.store.update((d) => {
			d.scenarios!.find((s) => s.id === 'S2')!.overrides![0]!.value = 0.8;
		}, 'speed');
		expect(ws.store.caseIds.map((c) => ws.store.caseStatus(c))).toEqual([
			'solved',
			'not_converged',
			'stale'
		]);
		const bundle = bundleOf(ws, ALL);
		const flags = readSheet(bundle, 'flags');
		expect(flags.rows.map((r) => [flags.get(r, 'Case id'), flags.get(r, 'Results')])).toEqual([
			['S1', 'Did not converge']
		]);
		const nodes = readSheet(bundle, 'nodes');
		const marks = new Map(
			nodes.rows.map((r) => [nodes.get(r, 'Case id'), nodes.get(r, 'Results')])
		);
		expect([...marks]).toEqual([
			[null, 'Current'],
			['S2', 'Out of date']
		]);
		expect(bundle.sheets.find((s) => s.id === 'flags')!.caption).toContain(
			' — includes a solve that did not converge'
		);
		expect(bundle.sheets.find((s) => s.id === 'nodes')!.caption).toContain(
			' — includes out-of-date results'
		);
		expect(bundle.sheets.find((s) => s.id === 'nodes')!.caption).not.toContain('did not converge');
		expect(bundle.warnings.map((w) => w.kind)).toEqual(['not_converged', 'stale']);
	});

	it('lists failed, not reached and not solved cases in About only', async () => {
		const ws = workspace(twoScenarios(), (id) =>
			id === 'S1' ? new TopologyError('No fixed head', []) : converged()
		);
		await ws.store.solve(undefined, null);
		await ws.store.solve(undefined, 'S1');
		expect(ws.store.caseIds.map((c) => ws.store.caseStatus(c))).toEqual([
			'solved',
			'failed',
			'not_solved'
		]);
		const bundle = bundleOf(ws, ALL);
		expect(new Set(readSheet(bundle, 'nodes').column('Case id'))).toEqual(new Set([null]));
		const about = readSheet(bundle, 'about');
		const value = (section: string, item: string) =>
			about.rows.find((r) => r[0] === section && r[1] === item)?.[2];
		expect(value('Case: Winter (S1)', 'Status')).toBe('Failed');
		expect(value('Case: Winter (S1)', 'Values in this file')).toBe(
			'No: the latest solve failed (No fixed head); results kept from an earlier version of the project are not used.'
		);
		expect(value('Case: Winter (S1)', 'Error')).toBe('No fixed head');
		expect(value('Case: Peak (S2)', 'Values in this file')).toBe('No: not solved.');

		const stopped = workspace(twoScenarios(), (id) =>
			id === 'S1' ? new NetworkError('The server is busy', 503) : converged()
		);
		await stopped.store.solveAll();
		expect(stopped.store.caseStatus('S2')).toBe('not_reached');
		const about2 = readSheet(bundleOf(stopped, ALL), 'about');
		expect(
			about2.rows.find((r) => r[0] === 'Case: Peak (S2)' && r[1] === 'Values in this file')?.[2]
		).toBe('No: not solved: the Solve all run stopped after a network error.');
	});

	it('never uses a failed case’s earlier response, even when revealed, and warns', async () => {
		let fail = false;
		const ws = workspace(pumpTransferExample(), () =>
			fail ? new TopologyError('Broken', []) : converged()
		);
		await ws.store.solve();
		lengthen(ws);
		fail = true;
		await ws.store.solve();
		expect(ws.store.caseStatus(null)).toBe('failed');
		expect(ws.store.results.response).not.toBeNull();
		const bundle = bundleOf(ws);
		expect(sheetIds(bundle)).toEqual(['about', 'flags']);
		expect(readSheet(bundle, 'flags').rows).toEqual([]);
		expect(bundle.warnings.map((w) => w.kind)).toEqual(['failed_shown']);
		expect(bundle.sheets[0]!.caption).toBe(
			'About — Pump transfer between two tanks — no results in this file: Failed'
		);
	});
});

describe('project links (item 8)', () => {
	it('a current case links the current project; one link for every case it reproduces', async () => {
		const ws = workspace(twoScenarios(), () => converged());
		await ws.store.solveAll();
		const about = readSheet(bundleOf(ws, ALL), 'about');
		const links = about.rows.filter(
			(r) => r[0] === 'Project links' && /^Link \d+$/.test(r[1] as string)
		);
		expect(links.map((r) => r[2])).toEqual([projectUrl(ws.store.project, PAGE.origin)]);
		expect(about.rows.find((r) => r[1] === 'Link 1 reproduces')?.[2]).toBe(
			'Base case; Winter (S1); Peak (S2)'
		);
	});

	it('an out-of-date case of a 1.1.0 link solved under 1.2.0 records 1.2.0 in its link', async () => {
		const project = { ...pumpTransferExample(), methodVersion: '1.1.0' };
		const ws = workspace(project, () => converged({ methodVersion: '1.2.0' }));
		await ws.store.solve();
		expect(ws.store.sentProjectFor(null)!.methodVersion).toBe('1.1.0');
		lengthen(ws);
		const about = readSheet(bundleOf(ws), 'about');
		const value = (item: string) => about.rows.find((r) => r[1] === item)?.[2];
		expect(value('Calculation methods version')).toBe('1.2.0');
		expect(value('Calculation methods changed')).toContain(
			'last solved with calculation methods version 1.1.0'
		);
		const linked = decodeProject(fragmentOf(value('Link 1') as string));
		expect(linked.methodVersion).toBe('1.2.0');
		expect(linked.connections.find((c) => c.id === 'L3')!.piping.pipes[0]!.length).toBe(60);
	});

	it('with the checkbox off: no link, and the file says it was left out', async () => {
		const ws = workspace(pumpTransferExample(), () => converged());
		await ws.store.solve();
		const bundle = bundleOf(ws, { ...SHOWN, link: false });
		const about = readSheet(bundle, 'about');
		expect(about.rows.some((r) => r[0] === 'Project links')).toBe(false);
		expect(about.rows.some((r) => typeof r[2] === 'string' && r[2].includes('/p#'))).toBe(false);
		expect(about.rows).toContainEqual([
			'Not in this file',
			'Project link',
			'left out when exported'
		]);
		expect(about.rows).toContainEqual(['Results', 'Project link', 'Left out when exported']);
		expect(bundle.omitted).toContainEqual({
			what: 'Project link',
			reason: 'left out when exported'
		});
	});

	it('a link longer than a cell gives a note in the workbook and the full link in about.csv', async () => {
		// Random text, so the link cannot compress below a cell's 32,767 characters.
		let x = 7;
		const noise = Array.from({ length: 60_000 }, () => {
			x ^= x << 13;
			x ^= x >>> 17;
			x ^= x << 5;
			return String.fromCharCode(33 + ((x >>> 0) % 90));
		}).join('');
		const input = fixtureInput('pump-transfer');
		input.project = {
			...input.project,
			metadata: { ...input.project.metadata, description: noise }
		};
		const url = projectUrl(input.project, input.origin);
		expect(url.length).toBeGreaterThan(32_767);
		const xlsx = readSheet(buildExport(input), 'about');
		expect(xlsx.rows.find((r) => r[1] === 'Link 1')?.[2]).toBe(
			`Not included: ${url.length} characters, more than a spreadsheet cell holds; copy it from Share in the app`
		);
		const csvInput = { ...input, options: { ...input.options, format: 'csv' as const } };
		const zip = readZip(await blobBytes(await writeCsvZip(buildExport(csvInput))));
		const about = entryText(zip, 'results 2026-10-25 1432/about.csv');
		expect(about).toContain(`Project links,Link 1,${url}\r\n`);
	});
});

describe('Compare cases (item 9)', () => {
	it('values and exact differences equal compareCells’, with no "Same"', async () => {
		const ws = workspace(twoScenarios(), (id) =>
			id === 'S1'
				? converged({
						pumpResults: { P1: pumpResult({ operatingFlow: 0.018, operatingHead: 23.5 }) },
						linkResults: {
							...pumpTransferSolved().linkResults,
							L2: link({ flow: 0.018, velocity: 3.6 })
						}
					})
				: converged()
		);
		await ws.store.solveAll();
		ws.compareRows = [
			{ quantity: 'status' },
			{ quantity: 'pumpFlow', elementId: 'P1' },
			{ quantity: 'pumpHead', elementId: 'P1' },
			{ quantity: 'linkVelocity', elementId: 'L2' },
			{ quantity: 'portPressure', elementId: 'P1', portId: 'discharge' },
			{ quantity: 'valveState', elementId: 'V1' },
			{ quantity: 'lowestPressure' }
		];
		const bundle = bundleOf(ws, ALL);
		const t = readSheet(bundle, 'compare-cases');
		expect(t.column('Row').slice(0, 2)).toEqual(['Status', 'Solved at']);
		const prefs = ws.displayUnits;
		const f = new Formatter(prefs);
		const solved = ws.store.caseIds.map((c) => ws.store.resultsFor(c).response!.solvedState);
		const columns: CompareColumn[] = solved.map((s) => ({ solved: s, converged: true }));
		for (const row of ws.compareRows.slice(1)) {
			const spec = QUANTITIES[row.quantity];
			const exported = t.rows.find(
				(r) =>
					t.get(r, 'Quantity') === spec.label && t.get(r, 'Element id') === (row.elementId ?? null)
			)!;
			const cells = compareCells(row, columns, ws.labelsProject, prefs);
			const base = spec.value(solved[0]!, row) as number | string;
			const scenario = spec.value(solved[1]!, row) as number | string;
			if (typeof base === 'string') {
				expect(t.get(exported, 'Base case')).toBe(base);
				expect(t.get(exported, 'Winter (S1): difference from base')).toBeNull();
				continue;
			}
			const unit = displayUnit(spec.category!, prefs);
			expect(t.get(exported, 'Base case')).toBe(fromSI(base, unit));
			expect(t.get(exported, 'Winter (S1)')).toBe(fromSI(scenario as number, unit));
			const exact = (scenario as number) - base;
			expect(t.get(exported, 'Winter (S1): difference from base')).toBe(fromSI(exact, unit));
			expect(cells[1]!.diff!.title).toBe(`Difference: ${f.value(exact, spec.category!)}`);
			const pct = t.labels.indexOf('Winter (S1): difference from base') + 1;
			expect(exported[pct]).toBe(
				spec.relative && base !== 0 ? (exact / Math.abs(base)) * 100 : null
			);
		}
		expect(t.rows.flat()).not.toContain('Same');
		expect(t.column('Row')).toContain('Network · Lowest pressure (where)');
	});
});

// proposals/open-defects.md S1: About names the network's extremes as the Summary names them, the
// first row of the table the Summary's link sorts (results.ts lowestPressureNode, fastestLink).
describe('About names the extremes the Summary names (proposals/open-defects.md S1)', () => {
	it('of values exactly equal, the element its table lists first, whatever order the API gave', async () => {
		// Made-up results: the discharge tank first in the API's order, at the pump suction's
		// pressure exactly; L3 before L2, at 4 m/s and −4 m/s (L2's flow against its drawn direction).
		const { nodeResults, linkResults } = pumpTransferSolved();
		const { 'R2:port_1': tank, ...rest } = nodeResults;
		const ws = workspace(pumpTransferExample(), () =>
			converged({
				nodeResults: {
					'R2:port_1': tank!,
					...rest,
					'P1:suction': {
						...rest['P1:suction']!,
						pressure: tank!.pressure,
						absolutePressure: tank!.absolutePressure
					}
				},
				linkResults: {
					L3: linkResults.L3!,
					L1: linkResults.L1!,
					L2: link({ flow: -0.02, velocity: -4 })
				}
			})
		);
		await ws.store.solve();
		const about = readSheet(bundleOf(ws), 'about');
		const at = (label: string) => about.rows.find((r) => r[1] === label)?.[2];
		expect(at('Lowest static pressure at')).toBe('Suction of Transfer pump');
		expect(at('Highest velocity in')).toBe('Transfer pump → Discharge isolation valve');
	});

	it('of an out-of-date case, the element the Summary and Compare cases name, ordered as the project is now (review S1-R1)', async () => {
		// Made-up results: the valve's inlet and the discharge tank tie exactly at the lowest
		// pressure, the valve first in the project as solved; L3 before L2 in the API's order, at one
		// speed, the fastest. Deleting the valve with its connections, not joining them, puts its
		// port and L2 and L3 after the rest in the tables the Summary's links sort (results.ts
		// nodeTable, linkTable; the rest in the API's order), so the Summary names the tank and L3;
		// About, naming from the project as sent, must pick them too.
		const { nodeResults, linkResults } = pumpTransferSolved();
		const tie = { pressure: -5000, absolutePressure: nodeResults['R2:port_1']!.absolutePressure };
		const ws = workspace(twoScenarios(), () =>
			converged({
				nodeResults: {
					...nodeResults,
					'V1:inlet': { ...nodeResults['V1:inlet']!, ...tie },
					'R2:port_1': { ...nodeResults['R2:port_1']!, ...tie }
				},
				linkResults: {
					L3: link({ flow: 0.03, velocity: 6 }),
					L1: linkResults.L1!,
					L2: link({ flow: 0.03, velocity: 6 })
				}
			})
		);
		await ws.store.solveAll();
		expect(ws.remove('V1', false)).toBe(true);
		expect(ws.store.caseStatus(null)).toBe('stale');
		const solved = ws.store.resultsFor(null).response!.solvedState;
		expect(lowestPressureNode(solved, ws.labelsProject)).toMatchObject({
			componentId: 'R2',
			portId: 'port_1'
		});
		expect(fastestLink(solved, ws.labelsProject)?.id).toBe('L3');
		const bundle = bundleOf(ws, ALL);
		const about = readSheet(bundle, 'about');
		const compare = readSheet(bundle, 'compare-cases');
		const where = compare.rows.find((r) => r.includes('Lowest pressure (where)'))!;
		for (const label of ['Base case', 'Winter (S1)', 'Peak (S2)']) {
			const at = (item: string) =>
				about.rows.find((r) => r[0] === `Case: ${label}` && r[1] === item)?.[2];
			expect(at('Lowest static pressure at'), label).toBe('Port 1 of Discharge tank');
			expect(compare.get(where, label), label).toBe('Port 1 of Discharge tank');
			// Named from the project as solved, where L3 still runs from the valve to the tank.
			expect(at('Highest velocity in'), label).toBe('Discharge isolation valve → Discharge tank');
		}
	});
});

describe('Compare cases reads a connection on it as it is now (rows name its ends now)', () => {
	/** Reverse L3 (ends swapped, pipes in the other order), as Build's turning of a connection does. */
	function reverseL3(ws: Workspace): void {
		const result = ws.store.update((d) => {
			const c = d.connections.find((x) => x.id === 'L3')!;
			[c.fromComponentId, c.toComponentId] = [c.toComponentId, c.fromComponentId];
			[c.fromPortId, c.toPortId] = [c.toPortId, c.fromPortId];
			c.piping = reversePiping(c.piping);
		}, 'reverse');
		expect(result.ok).toBe(true);
	}
	/** The solver's L3: from the discharge tank once reversed, so its flow and head loss are negative. */
	const answer: Answer = (_id, p) => {
		const back = p.connections.find((c) => c.id === 'L3')?.fromComponentId === 'R2';
		return back
			? converged({
					linkResults: {
						...pumpTransferSolved().linkResults,
						L3: link({ flow: -0.02, velocity: -4, headLoss: -8 })
					}
				})
			: converged();
	};
	const l3Rows = [
		{ quantity: 'linkFlow', elementId: 'L3' },
		{ quantity: 'linkHeadLoss', elementId: 'L3' }
	] as const;

	it('gives a case solved before a reversal with the other sign, and About says which', async () => {
		const ws = workspace(twoScenarios(), answer);
		await ws.store.solveAll();
		reverseL3(ws);
		await ws.store.solve(); // the base again; Winter and Peak stay out of date
		ws.compareRows = [...l3Rows];
		const bundle = bundleOf(ws, ALL);
		const t = readSheet(bundle, 'compare-cases');
		const row = (quantity: string) =>
			t.rows.find((r) => t.get(r, 'Element id') === 'L3' && t.get(r, 'Quantity') === quantity)!;
		for (const [quantity, si, unit] of [
			['Flow', -0.02, 'L/s'],
			['Head loss', -8, 'm']
		] as const) {
			expect(t.get(row(quantity), 'Base case')).toBe(fromSI(si, unit));
			expect(t.get(row(quantity), 'Winter (S1)')).toBe(fromSI(si, unit));
			expect(t.get(row(quantity), 'Winter (S1): difference from base')).toBe(0);
		}
		const sign = readSheet(bundle, 'about').rows.find((r) => r[1] === 'Sign: Compare cases');
		expect(sign?.[2]).toContain('Discharge tank → Discharge isolation valve · Flow (Winter (S1))');
	});

	it('leaves out what a case solved before an end moved cannot place, and says so', async () => {
		const ws = workspace(twoScenarios(), () => converged());
		await ws.store.solveAll();
		expect(ws.insert('L3', 'gate')).toBe('V2');
		await ws.store.solve();
		ws.compareRows = [...l3Rows];
		const bundle = bundleOf(ws, ALL);
		const t = readSheet(bundle, 'compare-cases');
		const loss = t.rows.find(
			(r) => t.get(r, 'Element id') === 'L3' && t.get(r, 'Quantity') === 'Head loss'
		)!;
		// L3 now ends at the new valve: its head loss as solved was to the tank.
		expect(t.get(loss, 'Winter (S1)')).toBeNull();
		const what =
			'Compare cases: Discharge isolation valve → Gate valve V2 · Head loss (Winter (S1))';
		expect(readSheet(bundle, 'about').rows).toContainEqual([
			'Not in this file',
			what,
			"its connection's ends changed since that case was solved"
		]);
		expect(bundle.omitted).toContainEqual({
			what,
			reason: "its connection's ends changed since that case was solved"
		});
	});

	it('leaves out the largest velocity of a case solved before a pipe was added, and says so', async () => {
		const ws = workspace(twoScenarios(), () => converged());
		await ws.store.solveAll();
		ws.editConnection('L3', 'add pipe segment', (c) => ({ ...c, piping: addPipe(c.piping) }));
		await ws.store.solve();
		ws.compareRows = [
			{ quantity: 'linkFlow', elementId: 'L3' },
			{ quantity: 'linkVelocity', elementId: 'L3' }
		];
		const bundle = bundleOf(ws, ALL);
		const t = readSheet(bundle, 'compare-cases');
		const row = (quantity: string) =>
			t.rows.find((r) => t.get(r, 'Element id') === 'L3' && t.get(r, 'Quantity') === quantity)!;
		// Winter's solve has no velocity of the pipe added: no largest velocity refers to L3 now.
		expect(t.get(row('Largest velocity'), 'Winter (S1)')).toBeNull();
		// Its flow is still the flow between the ports it was solved between (out of date).
		expect(t.get(row('Flow'), 'Winter (S1)')).toBe(fromSI(0.02, 'L/s'));
		const what =
			'Compare cases: Discharge isolation valve → Discharge tank · Largest velocity (Winter (S1))';
		const reason = "its connection's pipes changed since that case was solved";
		expect(readSheet(bundle, 'about').rows).toContainEqual(['Not in this file', what, reason]);
		expect(bundle.omitted).toContainEqual({ what, reason });
	});
});

describe('Compare cases: a pump with no NPSH margin ratio, where it cavitates or its NPSHr is 0 (docs/proposals/pumps-nits.md item 4, §11 leftovers L1 and L6; review E-0-2, E-1-2)', () => {
	// Made-up results (testing/results.ts). The base case's pump: NPSHr 0 at its flow and NPSHa
	// −2.521 m, so its margin is −2.521 m, it has no ratio and CAVITATION is raised (corpus
	// unit_rich1090 PU2). Winter's: a ratio, 6 ÷ 3.7. Peak's: NPSHr 0 and NPSHa 5 m, no ratio and
	// no cavitation, its margin given in the ratio's place since pumps-nits.md §11 (leftover L1).
	// Compare's default row for the pump is its ratio (the owner's Q3, "Ratio everywhere"): the
	// base case has no value, and no value there is no sign of a safe one, so its cell holds the
	// screen's words (compareCells' note), in the file's units, as Peak's does (§11, leftover L6;
	// before, the cells were empty and About gave the words).
	const cavitating = pumpResult({
		npshAvailable: -2.521,
		npshRequired: 0,
		npshMargin: -2.521,
		npshMarginRatio: null
	});
	const answer: Answer = (id) =>
		id === null
			? converged({
					pumpResults: { P1: cavitating },
					flags: [
						flag({
							code: 'CAVITATION',
							severity: 'invalid',
							message: 'made-up',
							componentId: 'P1'
						})
					]
				})
			: id === 'S1'
				? converged({
						pumpResults: {
							P1: pumpResult({
								npshAvailable: 6,
								npshRequired: 3.7,
								npshMargin: 2.3,
								npshMarginRatio: 6 / 3.7
							})
						}
					})
				: converged({
						pumpResults: {
							P1: pumpResult({
								npshAvailable: 5,
								npshRequired: 0,
								npshMargin: 5,
								npshMarginRatio: null
							})
						}
					});
	const ROW = 'Transfer pump · NPSH margin ratio';
	/** The two scenarios, shown in US customary units. */
	const imperial = () => {
		const p = twoScenarios();
		p.settings.units = { ...IMPERIAL_UNITS };
		return p;
	};

	for (const [units, head, peak] of [
		['display', '-8.271 ft', '16.4 ft'],
		['si', '-2.521 m', '5 m']
	] as const) {
		// Moved (§11, leftover L6), at greater strictness: the cells hold the words (before: null),
		// and About has no row for them (before: one per case with words).
		it(`gives in the base case's and Peak's ratio cells the screen's words, in the file's units, and About nothing for them (${units}: ${head})`, async () => {
			const ws = workspace(imperial(), answer);
			await ws.store.solveAll();
			// The defaults: the ratio's row, since the base case has a margin.
			expect(ws.compareRows).toBeNull();
			const bundle = bundleOf(ws, { ...ALL, units });
			const t = readSheet(bundle, 'compare-cases');
			const row = t.rows.find((r) => t.get(r, 'Row') === ROW)!;
			expect(row).toBeDefined();
			expect(t.get(row, 'Base case')).toBe(`Cavitates (NPSHr 0): NPSH margin ${head}`);
			expect(t.get(row, 'Winter (S1)')).toBe(6 / 3.7);
			expect(t.get(row, 'Peak (S2)')).toBe(`NPSHr 0: NPSH margin ${peak}`);
			// No difference from a cell without a value.
			expect(t.get(row, 'Peak (S2): difference from base')).toBeNull();
			// The screen's words for that cell, in the file's units: −2.521 m, or ÷ 0.3048 m/ft.
			expect(String(Number((-2.521 / 0.3048).toPrecision(4)))).toBe('-8.271');
			const prefs = units === 'si' ? SI_UNITS : ws.displayUnits;
			expect(prefs.head).toBe(units === 'si' ? 'm' : 'ft');
			const columns: CompareColumn[] = ws.store.caseIds.map((c) => {
				const solved = ws.store.resultsFor(c).response!.solvedState;
				return { solved, converged: true, sent: null, inputs: null };
			});
			const cells = compareCells(
				{ quantity: 'pumpNpshMarginRatio', elementId: 'P1' },
				columns,
				ws.labelsProject,
				prefs
			);
			expect(new Formatter(prefs).value(-2.521, 'head')).toBe(head);
			expect(cells[0]!.note).toBe(`Cavitates (NPSHr 0): NPSH margin ${head}`);
			expect(cells[1]!.note).toBeUndefined();
			// Moved (pumps-nits.md §11, leftover L1): Peak's NPSHr 0 gives its margin, 5 m or
			// 5 ÷ 0.3048 ft; before, no note.
			expect(String(Number((5 / 0.3048).toPrecision(4)))).toBe('16.4');
			expect(cells[2]!.note).toBe(`NPSHr 0: NPSH margin ${peak}`);
			// The cells are the screen's notes, word for word.
			expect([t.get(row, 'Base case'), t.get(row, 'Peak (S2)')]).toEqual([
				cells[0]!.note,
				cells[2]!.note
			]);
			const about = readSheet(bundle, 'about').rows.filter((r) =>
				String(r[1]).startsWith(`Compare cases: ${ROW}`)
			);
			// The cells say it: About names none of them.
			expect(about).toEqual([]);
			// Nothing is left out: the API gives no value.
			expect(bundle.omitted.map((o) => o.what).join(' ')).not.toContain(ROW);
		});
	}

	// Moved (pumps-nits.md §11, leftovers L1 and L6): S2's NPSHr 0 has words, its margin, in its
	// cell; About has no Compare row, as before L1.
	it('says nothing in About, and no cavitation where none cavitates; S2’s cell holds its words', async () => {
		const ws = workspace(twoScenarios(), (id) =>
			id === null ? converged() : answer(id === 'S1' ? 'S1' : 'S2', pumpTransferExample())
		);
		await ws.store.solveAll();
		const bundle = bundleOf(ws, ALL);
		const about = readSheet(bundle, 'about').rows;
		expect(about.filter((r) => String(r[1]).startsWith('Compare cases: '))).toEqual([]);
		expect(about.flat().join(' ')).not.toMatch(/cavitat/i);
		const t = readSheet(bundle, 'compare-cases');
		const row = t.rows.find((r) => t.get(r, 'Row') === ROW)!;
		expect(t.get(row, 'Base case')).toBe(4);
		expect(t.get(row, 'Peak (S2)')).toBe('NPSHr 0: NPSH margin 5 m');
		const every = workspace(twoScenarios(), (id) =>
			id === null ? converged() : answer('S1', pumpTransferExample())
		);
		await every.store.solveAll();
		const none = readSheet(bundleOf(every, ALL), 'about').rows;
		expect(none.filter((r) => String(r[1]).startsWith('Compare cases: '))).toEqual([]);
	});

	it('writes the same words in compare-cases.csv, with no formula guard (they start with a letter)', async () => {
		const ws = workspace(twoScenarios(), answer);
		await ws.store.solveAll();
		const csv = bundleOf(ws, { ...ALL, format: 'csv', units: 'si' });
		const zip = readZip(await blobBytes(await writeCsvZip(csv)));
		const text = entryText(zip, `${csv.folder}/compare-cases.csv`);
		const line = text.split('\r\n').find((l) => l.includes(ROW))!;
		expect(line).toBeDefined();
		expect(line).toContain(',Cavitates (NPSHr 0): NPSH margin -2.521 m,');
		expect(line).toContain(',NPSHr 0: NPSH margin 5 m,');
		expect(line).not.toContain("'Cavitates");
		expect(line).not.toContain("'NPSHr");
	});
});

describe('system curves (item 12)', () => {
	it("give the chart table's reason for a point without a head; About lists those not computed", async () => {
		const curve = systemCurveResponse('P1', [1, 3]);
		const ws = testWorkspace(pumpTransferExample(), {
			solver: { solve: async () => converged(), systemCurve: async () => curve }
		});
		await ws.store.solve();
		const before = bundleOf(ws);
		expect(sheetIds(before)).not.toContain('system-curves');
		const reason = 'not computed: open the pump’s chart to compute it';
		expect(readSheet(before, 'about').rows).toContainEqual([
			'Results',
			'System curve of Transfer pump',
			`Not included: ${reason}`
		]);
		expect(before.omitted).toContainEqual({ what: 'System curve of Transfer pump', reason });
		ws.store.loadSystemCurve('P1');
		await new Promise((resolve) => setTimeout(resolve, 0));
		const t = readSheet(bundleOf(ws), 'system-curves');
		const solved = ws.store.results.response!.solvedState;
		const rows = pumpChartData(solved.pumpResults.P1!, ws.displayUnits, null, curve, {
			project: ws.labelsProject,
			solved: ws.store.solvedProject
		}).systemRows;
		expect(t.column('Reason')).toEqual(rows.map((r) => r.note || null));
		expect(t.column('Reason').filter((r) => r !== null)).toHaveLength(2);
		expect(t.column('Head')).toEqual([12, null, 22, null]);
		expect(t.column('Converged')).toEqual([true, false, true, false]);
	});

	it('say why a curve is not in the file: being computed, failed or cancelled', () => {
		const input = fixtureInput('pump-transfer');
		const say = (state: unknown) => {
			const c = { ...input.cases[0]!, systemCurves: { P1: state } } as (typeof input.cases)[number];
			const about = readSheet(buildExport({ ...input, cases: [c] }), 'about');
			return about.rows.find(
				(r) => r[0] === 'Results' && r[1] === 'System curve of Transfer pump'
			)?.[2];
		};
		expect(say({ status: 'loading' })).toBe('Not included: being computed when exported');
		expect(say({ status: 'error', message: 'Busy' })).toBe('Not included: failed: Busy');
		expect(say({ status: 'cancelled', by: 'user' })).toBe('Not included: cancelled');
	});

	it('count a pump whose only ready curve is an overlay range as included, and say so (review V1)', () => {
		const input = fixtureInput('pump-transfer');
		const ready = input.cases[0]!.systemCurves.P1!;
		if (ready.status !== 'ready') throw new Error('not ready');
		// Only the curve another case's chart drew over its own range: 0 to 0.03 m³/s.
		const overlay = {
			status: 'ready',
			curve: { ...ready.curve, flowRange: { ...ready.curve.flowRange, min: 0, max: 0.03 } }
		};
		for (const cases of ['shown', 'all'] as const) {
			const c = {
				...input.cases[0]!,
				systemCurves: { 'P1\u00000\u00000.03': overlay }
			} as (typeof input.cases)[number];
			const bundle = buildExport({ ...input, options: { ...input.options, cases }, cases: [c] });
			const t = readSheet(bundle, 'system-curves');
			expect(t.rows).toHaveLength(ready.curve.points.length);
			expect(new Set(t.column('Pump id'))).toEqual(new Set(['P1']));
			const about = readSheet(bundle, 'about').rows;
			const item = (name: string) => about.filter((r) => r[1] === name).map((r) => r[2]);
			expect(item('System curves included')).toEqual(['Transfer pump']);
			expect(item('System curve of Transfer pump')).toEqual([
				"Included only over another case's chart range (Flow from and Flow to in System curves), where it was drawn for comparison; its default range is not in the file (not computed: open the pump’s chart to compute it)"
			]);
			expect(
				about.filter((r) => r[0] === 'Not in this file' && /System curve/.test(String(r[1])))
			).toEqual([]);
			expect(bundle.omitted.filter((o) => /System curve/.test(o.what))).toEqual([]);
		}
		// With the default range ready too, nothing more is said.
		const both = {
			...input.cases[0]!,
			systemCurves: { P1: ready, 'P1\u00000\u00000.03': overlay }
		} as (typeof input.cases)[number];
		const bundle = buildExport({ ...input, cases: [both] });
		expect(readSheet(bundle, 'system-curves').rows).toHaveLength(2 * ready.curve.points.length);
		const about = readSheet(bundle, 'about').rows;
		expect(about.filter((r) => r[1] === 'System curves included').map((r) => r[2])).toEqual([
			'Transfer pump'
		]);
		expect(about.filter((r) => r[1] === 'System curve of Transfer pump')).toEqual([]);
	});
});

describe('boundary ports (item 11)', () => {
	it('appear only for a boundary with more than one port', () => {
		expect(sheetIds(buildExport(fixtureInput('pump-transfer')))).not.toContain('boundary-ports');
		const t = readSheet(buildExport(fixtureInput('scenarios')), 'boundary-ports');
		expect(new Set(t.column('Boundary id'))).toEqual(new Set(['R1']));
		expect(t.rows).toHaveLength(6);
	});
});

describe('determinism (item 14)', () => {
	const saved = { tz: process.env.TZ, api: process.env.PUBLIC_API_URL };
	afterEach(() => {
		process.env.TZ = saved.tz;
		if (saved.api === undefined) delete process.env.PUBLIC_API_URL;
		else process.env.PUBLIC_API_URL = saved.api;
	});

	const bytes = async (format: 'xlsx' | 'csv') => {
		const bundle = buildExport(fixtureInput('pump-transfer', { format }));
		return blobBytes(await (format === 'xlsx' ? writeXlsx(bundle) : writeCsvZip(bundle)));
	};

	it('the bytes do not change with the time zone, PUBLIC_API_URL or the build', async () => {
		process.env.TZ = 'Pacific/Honolulu';
		process.env.PUBLIC_API_URL = 'https://one.example';
		const a = [await bytes('xlsx'), await bytes('csv')];
		process.env.TZ = 'Asia/Kathmandu';
		process.env.PUBLIC_API_URL = 'https://two.example';
		const b = [await bytes('xlsx'), await bytes('csv')];
		expect(a).toEqual(b);
	});

	it('About’s source link is the input’s build commit’s, never this build’s', () => {
		const input = fixtureInput('pump-transfer');
		const about = readSheet(buildExport(input), 'about');
		expect(about.rows.find((r) => r[1] === 'Web app source, at that commit')?.[2]).toBe(
			sourceLinks(input.appVersion).source
		);
		const other = { ...input, appVersion: 'f'.repeat(40) };
		expect(
			readSheet(buildExport(other), 'about').rows.find(
				(r) => r[1] === 'Web app source, at that commit'
			)?.[2]
		).toBe(sourceLinks('f'.repeat(40)).source);
	});
});

describe('the name the dialog showed, the file the press (§12 item 36)', () => {
	const savedTz = process.env.TZ;
	afterEach(() => {
		process.env.TZ = savedTz;
	});

	it('the file name and the zip’s folder carry the minute shown; About, README.txt, the entries’ times and the workbook’s created time the press', async () => {
		process.env.TZ = 'Europe/Berlin'; // UTC+01:00 in November
		const ws = workspace(pumpTransferExample(), () => converged());
		await ws.store.solve();
		// Download pressed just after 16:21, before the dialog's minute tick: it still shows 16:20.
		const shown = new Date('2026-11-13T15:20:59.900Z');
		const pressed = new Date('2026-11-13T15:21:00.010Z');
		const csv = buildExport(
			exportInput(ws, { ...SHOWN, format: 'csv' }, pressed, PAGE, nameStamp(shown))
		);
		expect(csv.fileName).toBe(
			'Pump transfer between two tanks - results (CSV) 2026-11-13 1620.zip'
		);
		expect(csv.folder).toBe('results 2026-11-13 1620');
		expect(csv.created).toBe(pressed);
		expect(csv.readme).toContain('Exported at: 2026-11-13T16:21:00+01:00');
		expect(readSheet(csv, 'about').rows.find((r) => r[1] === 'Exported at')?.[2]).toBe(
			'2026-11-13T16:21:00+01:00'
		);
		const zip = readZip(await blobBytes(await writeCsvZip(csv)));
		expect(zip.map((e) => e.name.split('/')[0])).toEqual(zip.map(() => 'results 2026-11-13 1620'));
		// Each entry's DOS time is the press's local time, 16:21:00.
		expect(zip.map((e) => e.time)).toEqual(zip.map(() => (16 << 11) | (21 << 5)));

		const xlsx = buildExport(exportInput(ws, SHOWN, pressed, PAGE, nameStamp(shown)));
		expect(xlsx.fileName).toBe('Pump transfer between two tanks - results 2026-11-13 1620.xlsx');
		const parts = readZip(await blobBytes(await writeXlsx(xlsx)));
		expect(entryText(parts, 'docProps/core.xml')).toContain(
			'>2026-11-13T15:21:00Z</dcterms:created>'
		);
		// Without a name's time, the name is the press's (the snapshot's default).
		expect(buildExport(exportInput(ws, SHOWN, pressed, PAGE)).fileName).toBe(
			'Pump transfer between two tanks - results 2026-11-13 1621.xlsx'
		);
	});
});

describe('pump groups (D21, slice 4c)', () => {
	interface GroupCase {
		name: string;
		project: Project;
		solve: SolveResponse;
		groupCurve: { status: number; body: unknown };
		systemCurve: { status: number; body: unknown } | null;
	}
	const named = (name: string) =>
		(groupFixture.cases as unknown as GroupCase[]).find((c) => c.name === name)!;
	const parallel = named('parallel-ideal');
	const group = parallel.groupCurve.body as PumpGroupCurveResponse;
	const PUMPS = ['PA', 'PB'];

	function deferred<T>() {
		let resolve!: (value: T) => void;
		let reject!: (error: unknown) => void;
		const promise = new Promise<T>((res, rej) => {
			resolve = res;
			reject = rej;
		});
		return { promise, resolve, reject };
	}
	const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

	/** A real store over parallel-ideal whose group curves answer when told; a solve can fail. */
	function groupWorkspace() {
		const answers: ReturnType<typeof deferred<PumpGroupCurveResponse>>[] = [];
		const control = { fail: false };
		const ws = testWorkspace(parallel.project, {
			solver: {
				solve: async () => {
					if (control.fail) throw new TopologyError('No fixed head', []);
					return structuredClone(parallel.solve);
				},
				groupCurve: (_project, _ids, options = {}) => {
					const answer = deferred<PumpGroupCurveResponse>();
					options.signal?.addEventListener('abort', () =>
						answer.reject(new DOMException('The operation was aborted.', 'AbortError'))
					);
					answers.push(answer);
					return answer.promise;
				}
			}
		});
		return { ws, answers, control };
	}

	const groupLines = (bundle: ExportBundle) =>
		bundle.omitted.filter((o) => o.what.startsWith('Pump group'));

	it('a group curve being computed, failed or cancelled: left out with its state', async () => {
		const { ws, answers } = groupWorkspace();
		await ws.store.solve();
		ws.store.loadGroupCurve(PUMPS);
		await settle();
		expect(groupLines(bundleOf(ws))).toEqual([
			{ what: 'Pump group PA+PB', reason: 'group curve being computed when exported' }
		]);
		expect(sheetIds(bundleOf(ws))).not.toContain('pump-groups');
		answers[0]!.reject(new Error('boom'));
		await settle();
		expect(groupLines(bundleOf(ws))).toEqual([
			{ what: 'Pump group PA+PB', reason: 'group curve failed: boom' }
		]);
		expect(readSheet(bundleOf(ws), 'about').rows).toContainEqual([
			'Not in this file',
			'Pump group PA+PB',
			'group curve failed: boom'
		]);
		ws.store.loadGroupCurve(PUMPS, { retry: true });
		await settle();
		ws.store.cancelGroupCurve(PUMPS);
		await settle();
		expect(groupLines(bundleOf(ws))).toEqual([
			{ what: 'Pump group PA+PB', reason: 'group curve cancelled' }
		]);
	});

	it('refused for a PRV inside, its group system curve being computed: both said', async () => {
		const { ws, answers } = groupWorkspace();
		await ws.store.solve();
		ws.store.loadGroupCurve(PUMPS);
		await settle();
		const refused = named('prv-inside').groupCurve.body as {
			message: string;
			issues: TopologyIssue[];
		};
		answers[0]!.reject(new NotAStationError(refused.message, [refused.message], refused.issues));
		await settle();
		ws.store.loadGroupSystemCurve(PUMPS);
		await settle();
		expect(answers).toHaveLength(2);
		const words = refused.issues
			.map((issue) =>
				wordsText(
					refusalWords(issue, PUMPS, ws.store.project, {
						solved: ws.store.caseInputs(null)!,
						boxes: PUMPS
					})
				)
			)
			.join(' ');
		expect(groupLines(bundleOf(ws))).toEqual([
			{
				what: 'Pump group PA+PB',
				reason: `group system curve being computed when exported; group curve not defined: ${words}`
			}
		]);
	});

	it('ready, then the next solve fails: no values, so no group sheet and no group line', async () => {
		const { ws, answers, control } = groupWorkspace();
		await ws.store.solve();
		ws.store.loadGroupCurve(PUMPS);
		await settle();
		answers[0]!.resolve(group);
		await settle();
		expect(readSheet(bundleOf(ws), 'pump-groups').rows).toHaveLength(1);
		// An edit, then a solve that fails: the kept response is not used (Compare's rule).
		ws.store.update((d) => {
			d.connections[0]!.piping.pipes[0]!.length += 1;
		}, 'lengthen');
		control.fail = true;
		await ws.store.solve();
		expect(ws.store.caseStatus(null)).toBe('failed');
		// The store keeps the curves with the kept response; the export does not use them.
		expect(Object.keys(ws.store.groupCurvesFor(null))).toHaveLength(1);
		const bundle = bundleOf(ws);
		expect(bundle.sheets.find((s) => s.id === 'about')).toBeDefined();
		expect(sheetIds(bundle)).not.toContain('pump-groups');
		expect(groupLines(bundle)).toEqual([]);
	});

	it('ready, then solved again: the curves are forgotten, so none is computed', async () => {
		const { ws, answers } = groupWorkspace();
		await ws.store.solve();
		ws.store.loadGroupCurve(PUMPS);
		await settle();
		answers[0]!.resolve(group);
		await settle();
		expect(groupLines(bundleOf(ws))).toEqual([]);
		await ws.store.solve();
		const bundle = bundleOf(ws);
		expect(sheetIds(bundle)).not.toContain('pump-groups');
		expect(groupLines(bundle)).toEqual([
			{
				what: 'Pump groups',
				reason:
					'not computed: the Pumps together card under the pump chart computes them on request'
			}
		]);
	});

	it('ready, then a hydraulic edit: written and labelled out of date', async () => {
		const { ws, answers } = groupWorkspace();
		await ws.store.solve();
		ws.store.loadGroupCurve(PUMPS);
		await settle();
		answers[0]!.resolve(group);
		await settle();
		const result = ws.store.update((d) => {
			d.connections[0]!.piping.pipes[0]!.length += 1;
		}, 'lengthen');
		expect(result.ok).toBe(true);
		const bundle = bundleOf(ws);
		for (const id of ['pump-groups', 'pump-group-members', 'group-curves', 'group-curve-members']) {
			const t = readSheet(bundle, id);
			expect(t.rows.length, id).toBeGreaterThan(0);
			expect(new Set(t.column('Results')), id).toEqual(new Set(['Out of date']));
		}
		expect(readSheet(bundle, 'pump-groups').column('Group system curve')).toEqual([
			'Not computed: open the Pumps together card on this case, with these pumps ticked'
		]);
	});
});
